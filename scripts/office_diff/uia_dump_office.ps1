param(
    [Parameter(Mandatory = $true)]
    [Int64]$Hwnd,
    [Parameter(Mandatory = $true)]
    [ValidateSet("tabs", "active_tab", "backstage", "status_and_chrome", "dropdown")]
    [string]$Mode,
    [Parameter(Mandatory = $true)]
    [string]$OutJson,
    [string]$TabName = "",
    [string]$DropdownNamesCsv = "",
    [string]$SkipTabNamesCsv = ""
)

$DropdownNames = @()
if (-not [string]::IsNullOrWhiteSpace($DropdownNamesCsv)) {
    $DropdownNames = $DropdownNamesCsv.Split(",") | ForEach-Object { $_.Trim() } | Where-Object { $_ }
}
$SkipTabNames = @{}
if (-not [string]::IsNullOrWhiteSpace($SkipTabNamesCsv)) {
    foreach ($sn in $SkipTabNamesCsv.Split(",")) {
        $trimmed = $sn.Trim()
        if ($trimmed) { $SkipTabNames[$trimmed] = $true }
    }
}

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms

$AE = [System.Windows.Automation.AutomationElement]
$Cond = [System.Windows.Automation.Condition]
$PropCond = [System.Windows.Automation.PropertyCondition]
$TreeScope = [System.Windows.Automation.TreeScope]
$ControlType = [System.Windows.Automation.ControlType]
$SelPattern = [System.Windows.Automation.SelectionItemPattern]::Pattern
$ExpPattern = [System.Windows.Automation.ExpandCollapsePattern]::Pattern
$InvPattern = [System.Windows.Automation.InvokePattern]::Pattern

function Get-SafeProp {
    param($El, $Getter)
    try { return & $Getter $El } catch { return $null }
}

function Get-RectObj {
    param($El)
    try {
        $r = $El.Current.BoundingRectangle
        if ([double]::IsInfinity($r.Left) -or [double]::IsNaN($r.Left)) { return $null }
        return @{
            x = [int][Math]::Round($r.Left)
            y = [int][Math]::Round($r.Top)
            w = [int][Math]::Round($r.Width)
            h = [int][Math]::Round($r.Height)
        }
    } catch {
        return $null
    }
}

function Convert-ElementInfo {
    param($El)
    $ct = Get-SafeProp $El { param($e) $e.Current.ControlType.ProgrammaticName -replace '^ControlType\.', '' }
    return @{
        name = [string](Get-SafeProp $El { param($e) $e.Current.Name })
        control_type = [string]$ct
        automation_id = [string](Get-SafeProp $El { param($e) $e.Current.AutomationId })
        class_name = [string](Get-SafeProp $El { param($e) $e.Current.ClassName })
        access_key = [string](Get-SafeProp $El { param($e) $e.Current.AccessKey })
        accelerator_key = [string](Get-SafeProp $El { param($e) $e.Current.AcceleratorKey })
        help_text = [string](Get-SafeProp $El { param($e) $e.Current.HelpText })
        is_enabled = [bool](Get-SafeProp $El { param($e) $e.Current.IsEnabled })
        rect = Get-RectObj $El
    }
}

function Get-ChildrenList {
    param($El)
    $out = @()
    try {
        $col = $El.FindAll($TreeScope::Children, $Cond::TrueCondition)
        for ($i = 0; $i -lt $col.Count; $i++) {
            $out += $col.Item($i)
        }
    } catch {}
    return $out
}

function Find-RibbonRoot {
    param($MainEl)
    $tabCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Tab)
    $tabs = $MainEl.FindAll($TreeScope::Descendants, $tabCond)
    $best = $null
    $bestCount = -1
    for ($i = 0; $i -lt $tabs.Count; $i++) {
        $t = $tabs.Item($i)
        $itemCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::TabItem)
        $items = $t.FindAll($TreeScope::Descendants, $itemCond)
        if ($items.Count -gt $bestCount) {
            $bestCount = $items.Count
            $best = $t
        }
    }
    return $best
}

function Walk-RibbonGroup {
    param($GroupEl)
    $controls = @()
    $hasLauncher = $false
    $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker

    function Recurse-Controls {
        param($Node, [int]$Depth)
        if ($null -eq $Node -or $Depth -gt 7) { return }
        $ch = $walker.GetFirstChild($Node)
        while ($null -ne $ch) {
            $ct = Get-SafeProp $ch { param($e) $e.Current.ControlType.ProgrammaticName -replace '^ControlType\.', '' }
            $nm = [string](Get-SafeProp $ch { param($e) $e.Current.Name })
            $aid = [string](Get-SafeProp $ch { param($e) $e.Current.AutomationId })
            if ($ct -in @("Button", "SplitButton", "MenuItem", "ComboBox", "Edit", "CheckBox", "RadioButton", "Spinner")) {
                if ($nm -match '对话框启动器|Dialog Box Launcher' -or $aid -match 'DialogLauncher|Launcher') {
                    $script:foundLauncher = $true
                } else {
                    $info = Convert-ElementInfo $ch
                    $script:groupControls += $info
                }
            }
            # Recurse into containers/panes/toolbars/groups (do not recurse inside ComboBox/Spinner internals)
            if ($ct -notin @("ComboBox", "Spinner", "Edit", "ScrollBar")) {
                Recurse-Controls $ch ($Depth + 1)
            }
            $ch = $walker.GetNextSibling($ch)
        }
    }

    $script:groupControls = @()
    $script:foundLauncher = $false
    Recurse-Controls $GroupEl 0
    return @{
        name = [string](Get-SafeProp $GroupEl { param($e) $e.Current.Name })
        control_type = [string](Get-SafeProp $GroupEl { param($e) $e.Current.ControlType.ProgrammaticName -replace '^ControlType\.', '' })
        has_launcher = $script:foundLauncher
        controls = $script:groupControls
    }
}

function Dump-ActiveTabGroups {
    param($MainEl, $RibbonRoot)
    # In Office 2010 NetUIHWND, the active tab panel appears as Pane/Group/ToolBar containers inside the Ribbon NetUIHWND
    $searchRoot = $MainEl
    if ($null -ne $RibbonRoot) {
        $parent = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($RibbonRoot)
        if ($null -ne $parent) {
            $grand = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($parent)
            if ($null -ne $grand) { $searchRoot = $grand } else { $searchRoot = $parent }
        }
    }
    $groups = @()
    $seenNames = @{}
    $grpCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::ToolBar)
    $tbCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Group)
    $orCond = New-Object System.Windows.Automation.OrCondition($grpCond, $tbCond)
    $found = $searchRoot.FindAll($TreeScope::Descendants, $orCond)
    for ($i = 0; $i -lt $found.Count; $i++) {
        $g = $found.Item($i)
        $gName = [string](Get-SafeProp $g { param($e) $e.Current.Name })
        $gClass = [string](Get-SafeProp $g { param($e) $e.Current.ClassName })
        if ([string]::IsNullOrWhiteSpace($gName)) { continue }
        # Skip QAT toolbar and top tab strip
        if ($gName -match '快速访问工具栏|Quick Access Toolbar|功能区选项卡|Ribbon Tabs') { continue }
        $r = Get-RectObj $g
        if ($null -eq $r -or $r.w -le 0 -or $r.h -le 0) { continue }
        $key = "$gName@$($r.x),$($r.y)"
        if ($seenNames.ContainsKey($key)) { continue }
        $seenNames[$key] = $true
        $wg = Walk-RibbonGroup $g
        if ($wg.controls.Count -gt 0) {
            $groups += $wg
        }
    }
    return $groups
}

function Dump-Qat {
    param($MainEl)
    $qatControls = @()
    $all = $MainEl.FindAll($TreeScope::Descendants, (New-Object $PropCond($AE::ControlTypeProperty, $ControlType::ToolBar)))
    for ($i = 0; $i -lt $all.Count; $i++) {
        $tb = $all.Item($i)
        $nm = [string](Get-SafeProp $tb { param($e) $e.Current.Name })
        if ($nm -match '快速访问工具栏|Quick Access Toolbar') {
            $children = Get-ChildrenList $tb
            foreach ($c in $children) {
                $qatControls += (Convert-ElementInfo $c)
            }
        }
    }
    return $qatControls
}

function Find-PopupItems {
    param($MainEl, [string]$ControlLabelBefore)
    Start-Sleep -Milliseconds 280
    $root = $AE::RootElement
    $popupList = New-Object System.Collections.Generic.List[object]
    $seen = @{}

    function Scan-Subtree {
        param($Container)
        if ($null -eq $Container) { return }
        $mCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::MenuItem)
        $bCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Button)
        $lCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::ListItem)
        [System.Windows.Automation.Condition[]]$conds = @($mCond, $bCond, $lCond)
        $orCond = New-Object System.Windows.Automation.OrCondition($conds)
        $col = $Container.FindAll($TreeScope::Descendants, $orCond)
        for ($j = 0; $j -lt $col.Count; $j++) {
            $el = $col.Item($j)
            $nm = [string](Get-SafeProp $el { param($e) $e.Current.Name })
            if ([string]::IsNullOrWhiteSpace($nm) -or $nm -eq $ControlLabelBefore) { continue }
            $r = Get-RectObj $el
            if ($null -eq $r -or $r.w -le 0 -or $r.h -le 0) { continue }
            if (-not $seen.ContainsKey($nm)) {
                $seen[$nm] = $true
                [void]$popupList.Add((Convert-ElementInfo $el))
            }
        }
    }

    # Check top-level NetUIHWND / Popup menus under Desktop Root
    $topWins = Get-ChildrenList $root
    foreach ($w in $topWins) {
        $cls = [string](Get-SafeProp $w { param($e) $e.Current.ClassName })
        $wName = [string](Get-SafeProp $w { param($e) $e.Current.Name })
        if ($cls -match 'NetUIHWND|Net UI Tool Window|#32768|MsoCommandBarPopup' -or $wName -match 'Net UI Tool Window') {
            Scan-Subtree $w
        }
    }
    # Also check child popup windows/menus inside MainEl
    $menuCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Menu)
    $winCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Window)
    [System.Windows.Automation.Condition[]]$pConds = @($menuCond, $winCond)
    $menus = $MainEl.FindAll($TreeScope::Descendants, (New-Object System.Windows.Automation.OrCondition($pConds)))
    for ($i = 0; $i -lt $menus.Count; $i++) {
        Scan-Subtree $menus.Item($i)
    }
    return ,$popupList.ToArray()
}

$mainEl = $AE::FromHandle([IntPtr]$Hwnd)
if ($null -eq $mainEl) {
    throw "Failed to resolve AutomationElement for HWND $Hwnd"
}

$result = @{
    mode = $Mode
    hwnd = $Hwnd
    window_title = [string](Get-SafeProp $mainEl { param($e) $e.Current.Name })
}

if ($Mode -eq "tabs") {
    $ribbonRoot = Find-RibbonRoot $mainEl
    $qat = Dump-Qat $mainEl
    $tabsOut = @()
    if ($null -ne $ribbonRoot) {
        $itemCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::TabItem)
        $tabItems = $ribbonRoot.FindAll($TreeScope::Descendants, $itemCond)
        for ($i = 0; $i -lt $tabItems.Count; $i++) {
            $ti = $tabItems.Item($i)
            $tInfo = Convert-ElementInfo $ti
            if ($SkipTabNames.ContainsKey($tInfo.name)) { continue }
            $parentEl = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetParent($ti)
            $parentName = [string](Get-SafeProp $parentEl { param($e) $e.Current.Name })
            $parentCt = [string](Get-SafeProp $parentEl { param($e) $e.Current.ControlType.ProgrammaticName -replace '^ControlType\.', '' })
            $selected = $false
            try {
                $pat = $ti.GetCurrentPattern($SelPattern)
                $pat.Select()
                $selected = $true
                Start-Sleep -Milliseconds 260
            } catch {
                $selected = $false
            }
            $groups = @()
            if ($selected) {
                $groups = Dump-ActiveTabGroups $mainEl $ribbonRoot
            }
            $tabsOut += @{
                name = $tInfo.name
                access_key = $tInfo.access_key
                automation_id = $tInfo.automation_id
                parent_name = $parentName
                parent_type = $parentCt
                selected = $selected
                groups = $groups
            }
        }
    }
    $result["qat"] = $qat
    $result["tabs"] = $tabsOut
}
elseif ($Mode -eq "active_tab") {
    $ribbonRoot = Find-RibbonRoot $mainEl
    if ($TabName) {
        $itemCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::TabItem)
        $tabItems = $ribbonRoot.FindAll($TreeScope::Descendants, $itemCond)
        for ($i = 0; $i -lt $tabItems.Count; $i++) {
            $ti = $tabItems.Item($i)
            $nm = [string](Get-SafeProp $ti { param($e) $e.Current.Name })
            if ($nm -eq $TabName -or $nm -like "*$TabName*") {
                try {
                    $ti.GetCurrentPattern($SelPattern).Select()
                    Start-Sleep -Milliseconds 260
                } catch {}
                break
            }
        }
    }
    $result["groups"] = Dump-ActiveTabGroups $mainEl $ribbonRoot
}
elseif ($Mode -eq "dropdown") {
    $ribbonRoot = Find-RibbonRoot $mainEl
    $dropdownsOut = @()
    $bCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Button)
    $sCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::SplitButton)
    $mCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::MenuItem)
    [System.Windows.Automation.Condition[]]$ddConds = @($bCond, $sCond, $mCond)
    $orCond = New-Object System.Windows.Automation.OrCondition($ddConds)
    $candidates = $mainEl.FindAll($TreeScope::Descendants, $orCond)
    foreach ($targetName in $DropdownNames) {
        $matched = $null
        # Pass 1: exact name match
        for ($i = 0; $i -lt $candidates.Count; $i++) {
            $c = $candidates.Item($i)
            $nm = [string](Get-SafeProp $c { param($e) $e.Current.Name })
            $r = Get-RectObj $c
            if ($null -eq $r -or $r.w -le 0 -or $r.h -le 0) { continue }
            if ($nm -eq $targetName) {
                $matched = $c
                break
            }
        }
        # Pass 2: substring fallback
        if ($null -eq $matched) {
            for ($i = 0; $i -lt $candidates.Count; $i++) {
                $c = $candidates.Item($i)
                $nm = [string](Get-SafeProp $c { param($e) $e.Current.Name })
                $r = Get-RectObj $c
                if ($null -eq $r -or $r.w -le 0 -or $r.h -le 0) { continue }
                if ($nm -like "*$targetName*") {
                    $matched = $c
                    break
                }
            }
        }
        if ($null -eq $matched) { continue }
        $mName = [string](Get-SafeProp $matched { param($e) $e.Current.Name })
        $opened = $false
        try {
            $ep = $matched.GetCurrentPattern($ExpPattern)
            $ep.Expand()
            $opened = $true
        } catch {
            try {
                # For SplitButton, look for inner dropdown button child first
                $subBtns = $matched.FindAll($TreeScope::Children, $bCond)
                if ($subBtns.Count -ge 2) {
                    $subBtns.Item($subBtns.Count - 1).GetCurrentPattern($InvPattern).Invoke()
                    $opened = $true
                } else {
                    $matched.GetCurrentPattern($InvPattern).Invoke()
                    $opened = $true
                }
            } catch {
                $opened = $false
            }
        }
        $popupItems = @()
        if ($opened) {
            $popupItems = @(Find-PopupItems $mainEl $mName)
            [System.Windows.Forms.SendKeys]::SendWait("{ESC}")
            Start-Sleep -Milliseconds 120
            [System.Windows.Forms.SendKeys]::SendWait("{ESC}")
            Start-Sleep -Milliseconds 120
        }
        $dropdownsOut += @{
            query = $targetName
            control_name = $mName
            opened = $opened
            items = $popupItems
        }
    }
    $result["dropdowns"] = $dropdownsOut
}
elseif ($Mode -eq "backstage") {
    $bCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Button)
    $btns = $mainEl.FindAll($TreeScope::Descendants, $bCond)
    $fileBtn = $null
    for ($i = 0; $i -lt $btns.Count; $i++) {
        $b = $btns.Item($i)
        $nm = [string](Get-SafeProp $b { param($e) $e.Current.Name })
        $aid = [string](Get-SafeProp $b { param($e) $e.Current.AutomationId })
        if ($nm -match '文件选项卡|File Tab|^文件$|^File$' -or $aid -eq 'FileTabButton') {
            $r = Get-RectObj $b
            if ($null -ne $r -and $r.w -gt 0) {
                $fileBtn = $b
                break
            }
        }
    }
    $backstageItems = @()
    $opened = $false
    if ($null -ne $fileBtn) {
        try {
            $fileBtn.GetCurrentPattern($InvPattern).Invoke()
            $opened = $true
            Start-Sleep -Milliseconds 450
            $mCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::MenuItem)
            $tCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::TabItem)
            [System.Windows.Automation.Condition[]]$bsConds = @($mCond, $tCond, $bCond)
            $bsCond = New-Object System.Windows.Automation.OrCondition($bsConds)
            $found = $mainEl.FindAll($TreeScope::Descendants, $bsCond)
            $seenBs = @{}
            for ($j = 0; $j -lt $found.Count; $j++) {
                $el = $found.Item($j)
                $info = Convert-ElementInfo $el
                if ([string]::IsNullOrWhiteSpace($info.name)) { continue }
                if ($null -eq $info.rect -or $info.rect.w -le 0 -or $info.rect.h -le 0) { continue }
                # Keep Backstage items (NetUIOutSpaceButton, NetUIAnchor, Backstage tabs, etc.), skip Ribbon/QAT chrome
                if ($info.class_name -notin @("NetUIOutSpaceButton", "NetUIAnchor", "NetUIRibbonTab", "NetUIThumbnailButton")) { continue }
                if ($info.class_name -eq "NetUIRibbonTab" -and $info.rect.y -lt 85) { continue }
                $key = "$($info.control_type)|$($info.name)"
                if (-not $seenBs.ContainsKey($key)) {
                    $seenBs[$key] = $true
                    $backstageItems += $info
                }
            }
        } catch {}
        [System.Windows.Forms.SendKeys]::SendWait("{ESC}")
        Start-Sleep -Milliseconds 180
    }
    $result["opened"] = $opened
    $result["items"] = $backstageItems
}
elseif ($Mode -eq "status_and_chrome") {
    $statusItems = @()
    $sbCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::StatusBar)
    $sbs = $mainEl.FindAll($TreeScope::Descendants, $sbCond)
    for ($i = 0; $i -lt $sbs.Count; $i++) {
        $sb = $sbs.Item($i)
        $desc = $sb.FindAll($TreeScope::Descendants, $Cond::TrueCondition)
        for ($j = 0; $j -lt $desc.Count; $j++) {
            $el = $desc.Item($j)
            $info = Convert-ElementInfo $el
            if ($info.name -or $info.control_type -in @("Slider", "Button", "Text")) {
                $statusItems += $info
            }
        }
    }
    $panes = @()
    $paneCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Pane)
    $editCond = New-Object $PropCond($AE::ControlTypeProperty, $ControlType::Edit)
    $orPane = New-Object System.Windows.Automation.OrCondition($paneCond, $editCond)
    $paneEls = $mainEl.FindAll($TreeScope::Descendants, $orPane)
    $seenPanes = @{}
    for ($i = 0; $i -lt $paneEls.Count; $i++) {
        $p = $paneEls.Item($i)
        $info = Convert-ElementInfo $p
        if (-not $info.name) { continue }
        $key = "$($info.control_type)|$($info.name)"
        if (-not $seenPanes.ContainsKey($key)) {
            $seenPanes[$key] = $true
            $panes += $info
        }
    }
    $result["status_bar"] = $statusItems
    $result["chrome_panes"] = $panes
}

$json = $result | ConvertTo-Json -Depth 10
$outDir = Split-Path -Parent $OutJson
if ($outDir -and -not (Test-Path $outDir)) {
    New-Item -ItemType Directory -Force -Path $outDir | Out-Null
}
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($OutJson, $json, $utf8NoBom)
Write-Output "UIA_OK:$Mode->$OutJson"
