# Changelog

All notable changes to ATBOffice are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- **Ledger (spreadsheets)**: Vertically centred cells of an `.xls` workbook are shown centred, and saving it as `.xlsx` no longer produces a file other applications reject.
- **Ledger (spreadsheets)**: An `.xls` workbook that holds an embedded document, such as a Word file, can be saved as `.xlsx`; it used to stop with an error.
- **Ledger (spreadsheets)**: Input messages without a restriction, stored values that are not numbers, and the fill patterns of XML spreadsheets are saved as valid `.xlsx`.
- **Lectern (presentations)**: Opening a text for editing no longer moves its bullets, numbers and lines, and text in vertical columns stays in them, with the caret, the selection and the arrow keys following the columns (Epic #1360, #1369, #1370).
- **Lectern (presentations)**: One shape after another opens on a double-click. Text lies on the front of a shape turned in space, which is shown flat while it is edited, and the text of a pie is in the middle of its ellipse (#1371).
- **Lectern (presentations)**: The SmartArt layouts Picture Strips, with its pictures, and Vertical Bracket List are drawn as in PowerPoint, and the text of turned gears is level (#1361-#1363).
- **Lectern (presentations)**: WordArt nobody edited is saved exactly as it was, shapes keep their place to the last unit, and gradients keep their tile and theme colours (#1366, #1367).
- **Lectern (presentations)**: Shadows of WordArt lean as the file says, and bent text has its shadow. The Deflate preset bends as in PowerPoint (#1366, #1367).
- **Lectern (presentations)**: Extruded shapes show their material under a two-point light, solids that face right have muted sides, and the border of a picture turns with it (#1364, #1365).
- **Shapes (all editors)**: Round arrows follow their adjust values, gears are solid, and the legs of a corner have the right width (#1361, #1365).
- **Charts (all editors)**: Data labels of bars and columns go where they were moved to, and clear the end of a column in any size (#1368).
- **Lectern (presentations)**: A deck that lists the authors of its comments in both the old and the new way can be opened in PowerPoint after saving, and an author list nobody changed stays as it was (#1389).
- **Lectern (presentations)**: Empty places for pictures in SmartArt show an icon while editing, and a formula too wide for its shape breaks before an operator (#1394).
- **Lectern (presentations)**: Lines of Square WordArt keep the space between them, and reflections of text are as long as in PowerPoint (#1393, #1395).
- **Shapes (all editors)**: SmartArt text on its side stands where the file says, and frames under a harsh light from the right and turned legacy arrows have the colours of PowerPoint (#1390-#1392).
- **Ledger (spreadsheets)**: Relative references in defined names count from the cell that uses the name, as in Excel, also when rows are inserted, cells are moved, or the name is edited in Define Name. `INDEX` in its own column is no circular reference any more, and `MATCH` passes by a text header over numbers (#1410).
- **Ledger (spreadsheets)**: A PivotTable saved without its cells, as Google Sheets does, is calculated on opening if it is in tabular form with one value field (#1411).
- **Charts (all editors)**: Axis titles without text are not shown, and a chart without any series has no title and no legend entries (#1409).

## [1.9.0] - 2027-01-01

### Added
- **Embedding**: Other PySide6 applications can show and edit Word, Excel and PowerPoint files in their own windows with `atboffice.embed`, and may leave the shell, the dialogs, the MCP server and the large resource folders out of their build (Epic #1345). See `docs/guide/embedding.md`.
- **All editors**: The document views have a read-only mode, in which people can select, copy, scroll and zoom but change nothing (#1348).
- **Packaging**: Added Windows Inno Setup EXE installer packaging (`095ae697`, `7e732f1c`).

### Fixed
- **Ledger (spreadsheets)**: Overtyping a cell, pasting, changing a font, resizing columns and hiding rows in an opened `.xlsx` workbook is saved; such an edit used to be lost when it was the only kind of change made (#1350).
- **Ledger (spreadsheets)**: A value picked from the list of a column's entries (Alt+Down) can be undone (#1350).
- **Lectern (presentations)**: Undo right after opening a table cell for typing no longer empties the cell (#1354).
- **Cross-platform tests**: Fixed tests to pass on Windows and macOS (#1344; `de219d5a`).

## [1.8.0] - 2026-12-31

### Added
- **Quire (word processor)**: WordArt made in Word 2010 or later is bent as its Transform preset says: waves, arches, circles and the others Lectern shows (#1247).

### Fixed
- **Ledger (spreadsheets)**: A chart sheet stays a chart sheet when the workbook is saved; Excel used to lose it. It is shown without cell headers and gridlines, and refuses cell edits (Epic #1149, #1150).
- **Ledger (spreadsheets)**: Workbooks whose parts are named in another case than their relationships say open with all their charts and texts, and charts that store no numbers read them from the cells (#1151).
- **Charts (all editors)**: Series have the automatic colours of Office whatever their order in the file, and value axes show their numbers in the format of the chart, such as degrees, percent or currency (#1152).
- **Ledger (spreadsheets)**: Rows with wrapped numbers are as high as the number shown needs, not up to three times as high (#1153).
- **Ledger (spreadsheets)**: Headers and footers show and print their fonts, sizes, bold, italic, underline and strikethrough. Page Layout view hides the rulers and page margins where the file says so (#1154).
- **Quire (word processor)**: Lines and polygons of older Word files (VML) are where the file puts them, with the text around them, and stay there when saved (Epic #1155, #1156). Polygons show their fill (#1157).
- **Quire (word processor)**: The gutter of a right-to-left section is at the right (#1158).
- **Quire (word processor)**: Distributed text spreads its letters over every line, the last one too (#1159).
- **Quire (word processor)**: Automatic text turns white only on shading as dark as Word asks for; it stays black on medium colours (#1160).
- **Lectern (presentations)**: A slide with colours mapped its own way, such as a black slide in a white presentation, keeps them when saved (Epic #1163, #1164). Backgrounds with a gradient use the colours the slide master assigns (#1165).
- **Lectern (presentations)**: Bullets have the colour the file gives them, and an empty paragraph shows no bullet (#1166).
- **Lectern (presentations)**: Text that is turned inside its shape is shown and saved that way, and text in a right triangle stays inside it (#1167).
- **Lectern (presentations)**: Shapes in a group keep their exact place and size when saved, also in groups with very small inner coordinates (#1168).
- **Lectern (presentations)**: 3-D shapes with a wireframe material show only their edges (#1169).
- **Lectern (presentations)**: Shadows keep their skew, alignment and other settings when the slide is saved (#1170).
- **Lectern (presentations)**: The text being edited no longer has a second dashed frame around its lines (#1171).
- **Quire (word processor)**: A table row added or deleted with Track Changes keeps its mark when saved. A deleted row has a pink tint, and accepting or rejecting the change removes or keeps the whole row (Epic #1173, #1174).
- **Quire (word processor)**: Shapes in groups of older Word files (VML) that leave a coordinate out are on the page again (#1175).
- **Quire (word processor)**: Several tabs in a row to a stop at the right margin no longer fill line after line with underscores (#1176).
- **Quire (word processor)**: A floating table in a header or footer is where the file puts it, no longer pushes the page text down, and text is set around it (#1177).
- **Quire (word processor)**: Text starts beside a floating table that another table pushed down, not above it (#1178).
- **Lectern (presentations)**: Text keeps and shows round and rectangular gradients, see-through gradient colours, and see-through or dotted outlines, and text that says it has no outline keeps saying so (Epic #1204, #1205).
- **Lectern (presentations)**: A shape whose glow has no radius no longer gets a halo when it is shown or saved (#1206).
- **Lectern (presentations)**: Labels in the turned parts of a SmartArt matrix are upright (#1207).
- **Lectern (presentations)**: Text centred in a box that is too low for it runs out above and below alike, not only below (#1208).
- **Lectern (presentations)**: Empty paragraphs are as high as the size the file gives them (#1209).
- **Lectern (presentations)**: A table whose style the file does not describe shows plain lines instead of the fills of the default style, and Medium Style 1 looks as in PowerPoint. The outer line of a table runs past merged cells at its edge (Epic #1211, #1212).
- **Lectern (presentations)**: The text of pyramids and other SmartArt that splits a shape and its text has the colour PowerPoint gives it, not white (#1213).
- **Lectern (presentations)**: Charts show the picture or texture behind them and the outline around them in its own width, and keep both when the chart is edited (#1214).
- **Lectern (presentations)**: Turned and stacked text in table cells is shown that way (#1215).
- **Drawing (all editors)**: The funnel shape is a cup with a hollow rim, as in Office (#1216).
- **Lectern (presentations)**: Text columns are filled one after the other, as PowerPoint does, not evened out (#1217).
- **Quire (word processor)**: Charts and SmartArt inside a group of shapes are shown with it, and stay when the group is taken apart (Epic #1222, #1223).
- **Quire (word processor)**: A shape type that a file only declares no longer shows as a grey "Picture" box that pushes the text aside (#1224).
- **Pictures (all editors)**: Icons in WMF and EMF pictures, such as the option buttons of a form, are see-through around their shape instead of having black corners (#1225).
- **Quire (word processor)**: SmartArt text shows its bullets and numbers (#1226).
- **Quire (word processor)**: Text in formulas keeps its colour, and a formula with a space beside it stays in line instead of being centred (#1227).
- **Quire (word processor)**: Acute, grave, ring and dot accents in formulas stand as close to the letter as the other accents (#1228).
- **Ledger (spreadsheets)**: Data bars of ranges with negative numbers start at a dashed zero line: negative bars run to the left, in their own colours, and 0 has no bar (Epic #1231, #1232).
- **Charts (all editors)**: A doughnut chart with several series shows a ring for each, with its labels, and its hole has the size the file gives it (#1233).
- **Charts (all editors)**: The boxes files put behind chart titles and legends are painted and saved, so white text on them can be read (#1234).
- **Ledger (spreadsheets)**: Captions of check boxes and option buttons are at the right, in the centre, at the top or at the bottom where the file says so (#1235).
- **Charts (all editors)**: Text boxes and arrows drawn on a chart are shown, and stay when the chart is edited (#1236).
- **Charts (all editors)**: Bars and columns have the outline the file gives them, with its colour, width and dashes, in the legend too. Charts in Quire take their colours from the theme of the document (Epic #1240, #1241).
- **Quire (word processor)**: The shadow of a shape no longer darkens a see-through fill; it is as weak as the fill (#1242).
- **Quire (word processor)**: Block arcs with a thick outline have no spike at a corner, and the glow round a shape is as strong and as wide as in Word (#1243).
- **Quire (word processor)**: Text boxes with vertical text that grow to fit it show all their lines (#1244).
- **Quire (word processor)**: SmartArt text has the font of the document's theme and is no longer cut off (#1245).
- **Quire (word processor)**: Delimiters such as ∥ and 〈 〉 in formulas do not run into what they enclose (#1246).
- **Lectern (presentations)**: Shapes filled with a picture keep and show its recolouring, such as grayscale or black and white, and its crop (Epic #1248, #1249).
- **Lectern (presentations)**: Charts of Office 2016, such as a waterfall, are still charts after the slide is saved; only their preview picture was left (#1250).
- **Lectern (presentations)**: A SmartArt Cycle Matrix without a stored drawing is laid out as in PowerPoint, with four quarters and a card of bullets for each (#1251).
- **Lectern and Quire**: Each paragraph of WordArt round a circle has a circle of its own (#1252).
- **Lectern (presentations)**: A paragraph that says it has no bullet no longer inherits one, also after its text is edited (#1253).
- **Lectern (presentations)**: A soft edge fades lines and their arrowheads too; a thin line with a wide soft edge is not seen, as in PowerPoint (#1254).
- **Ledger (spreadsheets)**: Data bars with a gradient end in a pale tint of their colour, as in Excel, no longer in white (Epic #1257, #1258).
- **Ledger (spreadsheets)**: The text of a header ends at its filter button instead of running on behind it. Cells in Tw Cen MT or Futura Lt BT get a narrow font where these are missing, so their text fits its column (#1259).
- **Charts (all editors)**: A title or legend that was moved by hand is shown there and stays there when saved (#1260).
- **Ledger (spreadsheets)**: On a sheet with data, Page Layout view asks for data only on the empty page under the pointer or with the active cell (#1261).
- **Charts (all editors)**: Charts with round corners show them, and the boxes of titles and legends show their shadows; both are kept when saved (#1262).
- **Quire (word processor)**: Text boxes with Mongolian vertical text show it from top to bottom, in lines that follow each other from left to right (Epic #1265, #1266).
- **Quire (word processor)**: Text and tables in triangles, ellipses and diamonds stay inside the shape (#1267).
- **Quire (word processor)**: A tab stop of a style that a paragraph clears no longer moves its text (#1268).
- **Quire (word processor)**: Shapes with 3-D rotation, depth, contour, bevel or wireframe look like solids (#1269).
- **Quire (word processor)**: WordArt of older Word files (VML) that is filled with a picture shows it instead of being white on white (#1270).
- **Charts (all editors)**: The outlines of the chart area and the plot area have the width, colour and dashes the file gives them (#1271). Data labels show the filled and shadowed boxes behind them (#1272).
- **SmartArt (all editors)**: Equation and Diverging Radial diagrams saved without a drawing have their own shapes instead of a list of bars; in Quire and Ledger Vertical Block List diagrams do too (#1273).
- **Quire (word processor)**: Text with a 3-D format shows its contour and bevel (#1274).
- **Quire (word processor)**: Text a document puts in its footnote separator is shown between the page and its footnotes (#1275).
- **Ledger (spreadsheets)**: Text boxes and shapes show the underlines of their text (double, heavy, dashed, wavy and the others) in the colour the file gives them, and keep them when saved (Epic #1287, #1288).
- **Ledger (spreadsheets)**: Letters of text boxes and shapes stand closer together or further apart where the file says so (#1289).
- **Ledger (spreadsheets)**: A PivotTable in compact form with the style Light 22 has bold headers and row labels in a grey grid, as in Excel (#1290).
- **Ledger (spreadsheets)**: PivotTable headers show a funnel when their field is filtered and an arrow when it is sorted. The [-] button of a number or date stands beside it, and such an item is at the right edge of its cell (#1291).
- **Charts (all editors)**: Data labels of line charts that were moved by hand keep off the frame of the chart, and wide ones are broken into lines, as in Excel (#1292).
- **Quire (word processor)**: A page background with a two-colour pattern has the colours of the file and repeats at its own size, instead of a black and white picture stretched over the page (Epic #1294, #1295).
- **Charts (all editors)**: Area charts show their data labels (#1296), and the value axis of 100% stacked charts ends at 100% (#1297).
- **Quire (word processor)**: The glow and shadow of a group of shapes are shown, and a shadow given to a group is saved (#1298).
- **Quire (word processor)**: Borders a table states are drawn where a cell side is "none" without a width, as Word does (#1299).
- **Quire (word processor)**: Horizontal lines of older Word files (VML) are as wide as the text, or the share of it the file asks for (#1300).
- **Quire (word processor)**: Tall brackets in equations no longer touch what follows them, and the limits of sums keep off the lines above and below (#1301).
- **Lectern (presentations)**: Outlines with a gradient are shown and saved with it, and see-through text stays see-through (Epic #1302, #1303).
- **Lectern (presentations)**: Text that is to stay upright is level in a turned shape, also while it is edited, and the text of arrow callouts stays in their box (#1304).
- **Lectern (presentations)**: 3-D shapes under an isometric camera are tilted and lit as in PowerPoint (#1305), and the sides of a 3-D shape have the colour of its outline (#1306).
- **Lectern (presentations)**: The SmartArt layouts Accent Process (#1307) and Continuous Block Process (#1308) look as in PowerPoint.
- **Charts (all editors)**: The legend beside stacked columns lists the series from the top of the columns down, and chart titles keep their line breaks (#1309).
- **Ledger (spreadsheets)**: Where the midpoint of a three-colour scale equals its lowest or highest value, cells have the colour of that end, as in Excel (Epic #1312, #1313).
- **Charts (all editors)**: 3-D bars and columns on a date axis stand where their dates are, with room for the months between them, and blank points no longer leave a flat box (#1314).
- **Charts (all editors)**: Single bars of a turned 3-D bar chart keep a colour of their own, and see-through colours of single bars and columns are shown and kept (#1315).
- **Quire (word processor)**: Strict Open XML documents stay Strict in every part when saved; Word used to refuse them as damaged. Files saved that way before are mended by saving them again (Epic #1318, #1319).
- **Quire (word processor)**: Page backgrounds with a pattern have their two colours the right way round (#1320).
- **Quire (word processor)**: Shapes and text boxes of older Word files (VML) show their gradients (#1321), and their slanted, double and embossed shadows (#1325).
- **Quire (word processor)**: An empty text box that fits its text no longer hides what lies behind it (#1322).
- **Charts (all editors)**: Stacked 3-D area charts are shown in perspective and stay 3-D, and the legend beside stacked areas lists the series from the top down (#1323).
- **Quire (word processor)**: A table column is wide enough for a table nested in it (#1324).
- **Lectern (presentations)**: Picture bullets are shown and kept when saved; they used to turn into dots (Epic #1326, #1327).
- **Lectern (presentations)**: The SmartArt layouts Picture Accent Blocks (#1328) and Table List (#1329) look as in PowerPoint.
- **Drawing (all editors)**: 3-D shapes under an off-axis isometric camera are tilted and show the right sides, also through an opening (#1330).
- **Lectern (presentations)**: 3-D shapes have the light PowerPoint gives them under a turned harsh light (#1330) and in perspective facing left (#1331).
- **Lectern (presentations)**: WordArt is saved without settings the file did not have, spaces after it take up room as in PowerPoint, and text in a missing Arial Black is as wide as it should be (#1332).
- **Charts (all editors)**: The bars side by side in a horizontal bar chart, and the legend beside them, run from the bottom up as in Excel (Epic #1335, #1336). Large or bold labels stand past the end of their bar, not on it (#1337).
- **Charts (all editors)**: A legend with a size of its own sets its lines closer before it leaves entries out (#1338).
- **Ledger (spreadsheets)**: A table heading whose cell is empty shows the name of its column (#1339).
- **Ledger (spreadsheets)**: Numbers in the Text format stand at the left of their cell (#1340).
- **All editors**: Opening a file in an open window makes that window active and gives the document the keyboard, so the blinking caret shows where a toolbar box or another window had it before. Quire shows the start of the opened document instead of the scroll position of the one before (#1342).
- **macOS**: Restored the blinking text caret after opening files on macOS (#1342; `079324fe`).
- **Tooling & Docs**: Added CDN asset links, interactive GUI CRUD checks, and the `atb-office-anything-diff` skill (`24f1e901`), and updated the cross-platform download/installation guide and documentation (`bf17bbea`, `3aff6339`).

## [1.7.0] - 2026-12-27

### Added
- **AI assistants (MCP)**: The downloads now contain the MCP server, and `atboffice --mcp` is the one command a client needs: it works in the running ATBOffice when that allows it, and on files otherwise; `--headless` always works on files (Epic #1064).
- **AI assistants (MCP)**: Tools > AI Assistant (MCP) Console starts and stops the server, shows every call an assistant makes and can undo its latest step, has ready-to-paste settings for Claude Desktop, Cursor, Antigravity and Claude Code with a connection test, and lists the open documents. A field in the status bar of every window shows the server's state and the call in progress (#1070).
- **AI assistants (MCP)**: Assistants can create documents, export them as PDF, PNG or any format the editor saves, and read a document's outline and selection in one call (#1068). Word and PowerPoint documents an assistant opened can be shown in a window, as workbooks could.
- **AI assistants (MCP)**: A setting restricts assistants to the documents that are open. An assistant never replaces another file without saying so (#1067).

### Fixed
- **Lectern (presentations)**: Pictures that fill a slide background or a shape keep their transparency and their tiles, on the slide and in the saved file; they used to become opaque and stretched (Epic #1073, #1074).
- **Lectern (presentations)**: Text filled with a picture shows and keeps the picture instead of a gradient, and WordArt with a "Transform" effect fills its shape as in PowerPoint (#1075).
- **Lectern (presentations)**: Turned shapes in a group that was stretched unevenly have their right size and place (#1076).
- **Lectern (presentations)**: Table rows are tall enough for text that wraps, the table's own fill is saved, and header text set to not bold stays that way (#1077).
- **Lectern (presentations)**: Right-to-left paragraphs have their bullet at the right and stay right-to-left when saved (#1078).
- **Lectern (presentations)**: Curved connectors with three or four bends are drawn as curves instead of boxes (#1079).
- **Lectern (presentations)**: The SmartArt Multidirectional Cycle shows rounded boxes and arrows that point both ways (#1080).
- **Quire, Ledger and Lectern**: Charts that mix areas, columns and lines show all their series, each on the axis the file gives it. In Ledger, editing a cell no longer replaces such a chart with an area chart when the workbook is saved (Epic #1081, #1082).
- **Quire, Ledger and Lectern**: Lines in a mixed chart have the markers and width of the file, or none, and the axis at the right labels every step (#1083).
- **Ledger (spreadsheets)**: A sheet saved with a cell far to the right selected opens at column A, as in Excel (#1083).
- **Ledger (spreadsheets)**: The outline shows no buttons for groups inside a collapsed group (#1084).
- **Ledger (spreadsheets)**: Captions of check boxes, buttons and other form controls have the font, size, colour and style of the file (#1085).
- **Ledger (spreadsheets)**: While an AutoFilter is on, the row numbers it leaves are blue, as in Excel (#1086).
- **Quire (word processor)**: Right-to-left tables show their first column at the right, and the ruler, column dragging and Insert Column follow what is shown (Epic #1087, #1088).
- **Quire (word processor)**: Endnotes are numbered i, ii, iii unless the file says otherwise, and the text of a footnote or endnote starts with its number (#1089).
- **Quire (word processor)**: Columns with "Line between" have the line on the page, not only in the dialog's preview (#1090).
- **Quire (word processor)**: Paragraph borders with a shadow show it (#1091).
- **Quire and Lectern**: The Wingdings frowning face, neutral face and raised hand show as such; the frowning face was a bullet (#1092).
- **Quire (word processor)**: Page backgrounds with a "from center" gradient repeat across the page as in Word (#1093).
- **Lectern (presentations)**: Decks with an embedded WAV sound open in PowerPoint again after saving; the sound used to be saved as a plain picture (Epic #1098, #1099).
- **Lectern (presentations)**: Glows and shadows in a theme colour are drawn in that colour and keep it when saved, instead of turning black (#1100).
- **Lectern (presentations)**: Charts with a theme of their own use its colours (#1101).
- **Quire, Ledger and Lectern**: Dates and formatted numbers along a chart's category axis show as such instead of as serial numbers, turned when they do not fit, and area charts are solid unless the file makes them see-through (#1102).
- **Quire, Ledger and Lectern**: Radar charts label their value axis, keep category labels clear of the web, have solid rings, and show a line in the legend (#1103).
- **Lectern (presentations)**: Undo takes back a command such as New Slide in one step; an extra "Edit" step used to come first (#1068).
- **AI assistants (MCP)**: Saving a password-protected document from an assistant keeps it protected, and a document is found in its window even before the first command has run in it (#1067).
- **Quire (word processor)**: Underlines with a colour of their own are drawn in it, and saving keeps the colour and its theme colour (Epic #1105, #1106).
- **Quire (word processor)**: Right-to-left paragraphs are on the side Word puts them when the alignment and the direction come from different places, such as a style and the paragraph (#1107).
- **Quire (word processor)**: Text in table cells can run up or down the page, with the caret, clicks and selection following it, and rows of empty cells are as low as in Word (#1108).
- **Quire (word processor)**: Vertically merged cells show the borders of every row they span (#1109).
- **Quire (word processor)**: A document that starts on an even page starts on page 2, without a blank page or swapped headers and footers later on (#1110).
- **Quire, Ledger and Lectern**: Charts of Strict OOXML files show their own data instead of a sample chart (Epic #1111, #1112).
- **Ledger (spreadsheets)**: Shapes and pictures turned by about 45 degrees or more keep their size, from the file, while they are turned and in the saved file. The handles of a turned object are at its own corners and sides, and it is turned on paper too (#1113).
- **Ledger (spreadsheets)**: Colours some programs write with an alpha byte of 0 are no longer invisible, and "Shrink to fit" makes text smaller instead of cutting it off (#1114).
- **Ledger (spreadsheets)**: Text that runs down is at the right edge of its cell unless aligned otherwise, and rotated text wraps and keeps its line breaks (#1115).
- **Ledger (spreadsheets)**: The red mark of a comment is in the corner of a merged cell, any part of which shows the comment. Equations in shapes are drawn, and stay in the file when a drawing is changed (#1116).
- **Lectern (presentations)**: WordArt sized to its shape keeps that size when saved instead of shrinking to 18 points, and arched text shows each line on its own arc, with its gradient and outline. Editing the text of such a shape no longer removes its "Transform" effect (Epic #1118, #1119).
- **Lectern (presentations)**: Black and white pictures use and keep the threshold of the file; it was always 50% (#1120).
- **Lectern (presentations)**: SmartArt organization charts show their levels and assistants as in PowerPoint, and the connector lines of SmartArt diagrams are drawn (#1121).
- **Lectern (presentations)**: Shapes with soft edges fade out towards their edges (#1122).
- **Lectern (presentations)**: Glows are as wide as in PowerPoint; they used to spread about three times as far (#1123).
- **Ledger (spreadsheets)**: Workbooks that do not say which program calculated them are calculated when opened, instead of showing placeholder results such as 0.00; results from linked workbooks stay (Epic #1125, #1126).
- **Ledger (spreadsheets)**: Saving keeps split windows, the first cell of frozen panes and the selection of every pane (#1127).
- **Quire, Ledger and Lectern**: 3-D line charts whose series have no outline show their lines instead of an empty grid (#1128).
- **Quire, Ledger and Lectern**: Vertical axis titles of stacked letters are drawn that way, and 3-D charts show the title of their depth axis (#1129).
- **Ledger (spreadsheets)**: Conditional formats draw and keep their borders, and headers and footers have the colours of the file in Page Layout view and in print (#1131).
- **Quire (word processor)**: Documents with grouped shapes of older Word versions are saved with one copy of the group; each save used to add more, with wrong sizes (Epic #1132, #1133).
- **Quire (word processor)**: Elbow connectors of older Word versions are lines with their arrow heads instead of white boxes, and shapes take the fill, outline and form their type gives them (#1134).
- **Quire (word processor)**: Text outlines may be gradients, double and dashed, and leave the letters clear (#1135).
- **Quire (word processor)**: Glows stay close to the letters, slanted text shadows are drawn, and text reflections fade as in Word. Glows of text in Ledger are tighter too (#1136).
- **Quire (word processor)**: Double, triple, thick-thin and thin-thick borders of tables, paragraphs and pages are drawn as separate lines (#1137).
- **Lectern (presentations)**: WordArt keeps its 3-D look when saved, and is drawn turned, extruded, outlined and bevelled. The "Curve" transforms have PowerPoint's curves, in Quire too (Epic #1140, #1141).
- **Lectern (presentations)**: Text without a size of its own takes PowerPoint's default size and is saved without one, so it no longer shrinks. Vertical text with centred columns stands in the middle of its shape (#1142).
- **Lectern (presentations)**: SmartArt Vertical Box Lists show bars on frames, and a Basic Block List shows its sub-items as bullets (#1143). The lowest boxes of an organization chart hang in a column (#1144).
- **Quire, Ledger and Lectern**: The equal and not-equal shapes follow their adjustments (#1145), and clouds have PowerPoint's outline (#1147).
- **Lectern (presentations)**: Tables show their outer shadow (#1146). Shapes with a bevel have lit rims, and text in a cloud wraps inside it (#1147).
- **CI & Docs**: Bounded `zypper` retries and skipped `publish-release` on cancelled jobs in release CI (`b34986e2`), and added/updated MCP user guide documentation (`3c4467b7`).

## [1.6.0] - 2026-12-26

### Added
- **Quire (word processor)**: Formulas show accents, bars, braces, limits and equation arrays, which used to stay invisible (Epic #1016, #1019).
- **Lectern (presentations)**: Reflections and glows of shapes, pictures and text are shown; they used to be kept in the file only (Epic #1029, #1034).
- **Quire (word processor)**: WordArt of older Word documents is drawn in its shape, such as an arch, a wave or a triangle, instead of as plain text (Epic #1046, #1051).

### Changed
- **Quire (word processor)**: Long documents with many sections open much faster; a 338-page book takes 4 seconds instead of 30 (#1017).
- **Quire (word processor)**: Comment balloons stand on a pale strip beside the page. Long comments are shortened so that all of them fit, with "..." where text is left out (#1021).
- **Quire, Ledger and Lectern**: Flat bar and column charts keep the gap width and overlap of the file (#1020).
- **Ledger (spreadsheets)**: Large workbooks full of formulas respond at once (Epic #1023, #1024). The first edit after opening a file, undo, redo, paste and fill recalculate only what depends on the cells they change. In a workbook with 118,000 formulas an edit takes under 0.1 seconds; it used to take minutes. Results stored in the file stay on show until something they depend on changes, unless the file asks for a full calculation.
- **Ledger (spreadsheets)**: Commands a protected sheet does not allow are greyed out, according to the permissions the sheet was protected with (#1025).
- **Quire, Ledger and Lectern**: Chart titles and legends without a colour of their own are black, and 3-D bar charts in perspective fill their chart area as in Excel (#1027).
- **Quire, Ledger and Lectern**: Ribbon groups close up before any of them folds away. In Ledger, the Insert, AutoSum, Fill and Clear buttons on the Home tab show their names (#1028).
- **Lectern (presentations)**: Presentations with large embedded fonts open several times faster; the fonts are unpacked once the slides are on the screen (#1032).

### Fixed
- **Updates**: The update window no longer crashes the application now and then when an update fails or is cancelled, nor when Esc is pressed during a download; Esc cancels the download. Closing the window during a download no longer freezes it for five seconds.
- **Ledger (spreadsheets)**: Formulas that use a defined name, a table column or a sheet name in different upper or lower case follow every edit, not only the first one (#1024).
- **Ledger (spreadsheets)**: Typing into a protected cell shows the warning once instead of once per key, and in the Ribbon the warning points to Review > Unprotect Sheet (#1025).
- **Ledger (spreadsheets)**: The vertical ruler of Page Layout view is no longer blank when the selected cell is on a page out of view (#1026).
- **Ledger (spreadsheets)**: Text in a Chinese font that is not installed is shown in a serif face, as in Excel (#1028).
- **Quire (word processor)**: Tab and Shift+Tab move between table cells again instead of leaving the document, also in nested tables (#1018).
- **Quire and Lectern**: SmartArt text on shapes that lie on their side reads level and stays inside them (#1019).
- **Quire (word processor)**: The space between Chinese characters and Latin text or digits is shown, dot leaders line up, thin character borders are grey, and the labels of Page Setup no longer show "&" (#1022).
- **Quire, Ledger and Lectern**: Clouds, cloud callouts, bevels, suns, multidocument symbols and double arrow callouts are filled solid instead of showing white holes (#1030).
- **Lectern (presentations)**: Curly quotes in vertical Chinese text lie on their side and take half a character, so columns break where PowerPoint breaks them (#1031).
- **Lectern (presentations)**: A new slide shows the prompts of its layout in the layout's own style, so they can be read on dark designs, and typing starts in that style. An object that only touches an empty placeholder's prompt no longer hides it (#1033).
- **Lectern (presentations)**: The status bar shows the name of the theme instead of "Master slideMaster1" (#1035).
- **Lectern (presentations)**: Presentations with a video or sound open in PowerPoint again after saving. The poster's crop and the play and pause actions are kept (Epic #1038, #1039).
- **Lectern (presentations)**: Pictures in a placeholder take their place, size and shape from the layout, and stay in the placeholder when saved (#1040).
- **Lectern (presentations)**: Saving keeps the diagonal borders, line details and theme colours of table cells. Changing one border or the shading leaves the rest as it was (#1041).
- **Lectern (presentations)**: Numbered lists go on after an indented paragraph without a number. Saving no longer writes the theme's font into text that follows the theme, and keeps the fonts of bullets (#1042).
- **Lectern (presentations)**: A bullet stays on the line of its text when the first word is wider than the line, and date fields with a format of their own show the text of the file (#1043).
- **Quire, Ledger and Lectern**: 3-D column charts with a depth axis are drawn in perspective as in PowerPoint: thinner columns that leave the rear series visible, series names along the depth axis, and fewer steps on the value axis (#1044).
- **Quire (word processor)**: Page borders with a shadow show it, and keep it when the document is saved (#1047).
- **Quire (word processor)**: Drop caps are as wide as their letters and stand beside the text or in the margin, instead of on top of the text (#1048).
- **Quire (word processor)**: Phonetic guides that Word stored as a field are shown together with their text, which used to be missing. The offset of a guide above its text is kept to (#1049).
- **Quire (word processor)**: Text watermarks from Word fill their shape in one line; of a Chinese watermark only the first character used to show (#1050).
- **Ledger (spreadsheets)**: Workbooks with array formulas open in Excel again after an edit; Ledger no longer mistakes the results of such a formula for other data and shows #SPILL! (Epic #1053, #1054).
- **Ledger (spreadsheets)**: SmartArt on a sheet is shown instead of a sample chart, and stays SmartArt when it is moved (#1055).
- **Ledger (spreadsheets)**: Gradient and hatched cell fills and diagonal borders are shown, and kept when the cell is edited. Excel keeps the formatting of rich text saved by Ledger, and colour codes no longer show in page headers (#1056).
- **Quire, Ledger and Lectern**: 3-D pie charts are drawn in 3-D with their slices pulled out, and show labels that were typed in or moved by hand. Narrow slices have their labels beside the pie (#1057).
- **Ledger (spreadsheets)**: Data bars with automatic ends start at zero, so the smallest value has a bar too. Workbooks whose conditional formatting was changed can be saved again (#1058).
- **Ledger (spreadsheets)**: Comments that stay open stand where Excel put them instead of covering the cells beside theirs (#1059).
- **Quire, Ledger and Lectern**: Scatter and bubble charts show upright gridlines (#1059).
- **Updater & Packaging**:
  - Gave the update dialog's thread one owner (#1045; `8ac1dad8`).
  - Ensured bundled fonts and package files are world-readable for macOS App Store validation (`ITMS-90255`; `686d5cf4`), and included hidden artifact files while guarding optional release uploads in CI (`8ae2e84b`).

## [1.5.0] - 2026-12-25

### Added
- **Ledger (spreadsheets)**: Excel 97–2003 workbooks (`.xls`) open with much more of their content (Epic #995, #1002, #1003):
  - Formulas, all defined names and sheet protection. Saved results stay on show until something they depend on changes. Formulas that refer to other workbooks, DDE links and data tables are kept as values.
  - Conditional formats, data validation and AutoFilter.
  - Pictures, basic shapes, text boxes, groups, charts and chart sheets. PivotTables remain values, and freeform shapes are left out.
- **Corpus audit**: `scripts/run_corpus_audit.py --compare-libreoffice` reports what LibreOffice keeps of each file and ATBOffice drops (#1009).
- **Quire (word processor)**: Word parity, round 7 (Epic #981, #986):
  - References: Insert Citation, Manage Sources and Bibliography, in the APA style. The sources are saved where Word keeps them. Documents with another citation style keep the text of their citations.
  - References: Mark Entry (Alt+Shift+X) with subentries, cross-references and Mark All, and Update Index. Insert > Index now fills in the entries and their pages.
  - Mailings: a Record box to go to a recipient, Update Labels, and Check for Errors.
  - File > Customize Toolbar: choose the commands of the Quick Access Toolbar and their order.
- **Lectern (presentations)**: Fonts embedded in a presentation are used while it is open, also those PowerPoint compressed (Epic #972, #976). An installed font of the same name is preferred.
- **Ledger (spreadsheets)**: Excel parity, round 6 (Epic #965, #970):
  - Insert > Sparklines: line, column and win/loss charts inside cells. Sparklines of opened files are now shown and printed, and move with their cells.
  - Review: Traditional to Simplified, Simplified to Traditional and Chinese Conversion for the selected cells or the whole sheet. Formulas stay as they are.
  - Format Text Effects (outline, shadow, glow and reflection) for the text of shapes and for chart titles.
  - File > Customize Toolbar: choose the commands of the Quick Access Toolbar and their order.
- **Quire (word processor)**: Word parity, round 6 (Epic #956, #961):
  - File > Protect Document: Mark as Final, Encrypt with Password, and Restrict Editing to reading. A protected document refuses edits from people and agents until the protection is taken off. A restriction with a password is kept in the file but does not lock the document.
  - Insert: Cover Page with three designs, Quick Parts (document properties and saved text), and a Signature Line to sign on by hand.
  - Review: Translate opens the selection or the whole document on the Google Translate website, after saying so, and puts the pasted translation into the text.
  - Mailings: Highlight Merge Fields, Rules (If...Then...Else, Next Record, Ask), Match Fields and Find Recipient.
- **Quire (word processor)**: Tables and text wrapping as in Word 2010 (Epic #932, #937, #939):
  - Edit Wrap Points: drag, add and delete the points text wraps around. Through wrapping lets text into the open areas of a picture.
  - Table Properties: Text Wrapping and a Positioning dialog for tables with text around them.
  - Format Object: Move object with text, Lock anchor, Allow overlap and Layout in table cell. Layout Options has Move with text, Fix position on page and See more.
 (Epic #925, #929):
  - Home: Phonetic Guide, Enclose Characters, and Asian Layout with Combine Characters, Two Lines in One and Fit Text. Files that already have them now show them.
  - Review: Traditional to Simplified, Simplified to Traditional and Chinese Conversion for the selection or the whole document.
  - Review: Compare shows the differences between two files as tracked changes in a new document. Text and table cells are compared; formatting, headers, footers and notes are not.
  - Drawing Tools: Text Fill, Text Outline and Format Text Effects (shadow, glow and reflection) for the text in shapes.
- **Ledger (spreadsheets)**: Text Fill, Text Outline and Text Effects for shapes and text boxes. Share Workbook explains that a workbook has one editor at a time and offers Track Changes instead.

### Fixed
- **Quire (word processor)**: Word files keep more when they are saved (Epic #995, #997–#1001):
  - Page references and tables of contents keep the page numbers of the file until you update fields. Before, a missing bookmark turned them into an error text. `\* roman` page numbers are lower case.
  - Right-to-left tables, vertical text in cells, emphasis marks, outline, shadow, emboss and similar character formatting, and settings that switch a style's formatting off.
  - Pictures inside text boxes stay in line with the text and keep their size.
  - Tracked paragraph formatting can be accepted or rejected, ranges people may edit in a protected document are kept, and a table inside a paragraph is no longer lost.
- **Ledger (spreadsheets)**: Conditional formats for whole columns no longer make a sheet slow, and large `.xls` files open about three times faster (#1008). Dates of `.xls` files are numbers with their own format. A print area of several ranges and "ignore blank" turned off in data validation survive a save.
- **Ledger (spreadsheets)**: The space between two ranges gives the cells they share, as in Excel (`B:B 3:3`); before, whole columns and rows made Ledger hang. Bond functions without a settlement date no longer calculate forever, and a formula that now gives an empty text no longer shows the old result from the file (Epic #995).
- Files with the wrong extension open by their content, for example an `.xlsx` workbook named `.xls`, and Save As offers the right name (#1005). OpenDocument files get a message that says what they are. Workbooks with a Word object in them are no longer refused as Word documents.
- The weekly corpus audit checks its files again; it had found none and passed (#996).
- **Ledger (spreadsheets)**: Excel parity, round 7 (Epic #988, #989–#994):
  - After you go to another sheet and save, only that sheet's tab is selected. Before, Excel could open the file with both sheets grouped and edit them together.
  - On displays at 200%, rows in 宋体, 新細明體, 微软雅黑 and Times New Roman and the row headers have the size Excel gives them. Heights stated in the file are saved unchanged.
  - A wrapped cell whose text fits on one line no longer gets a row two lines high.
  - Page Layout view has a vertical ruler, and both rulers follow the page of the active cell and mark the selected cells. Pages without data show "Click to add data".
  - A page setup that states no paper size is for Letter paper, as in Excel, no longer A4.
  - The levels of a compact PivotTable step right together with their [-] buttons.
  - Horizontal 3-D bar charts in perspective use the gap width of the file and have light side faces.
- **Quire (word processor)**: The space before a paragraph at the top of a page is kept where Word keeps it (#985): at the start of the document, after a next-page section break, and, in documents of Word 2010 and older, with Page break before. After the last two, the space after the previous paragraph is taken off it.
- **Quire (word processor)**: Word parity, round 7 (Epic #981, fixes #982–#987):
  - Saving keeps page numbering, the kind of section break, form protection, text direction, vertical alignment and the paper code of a section.
  - Saving keeps theme fonts and theme colours, "do not check spelling", bold and italic of complex scripts, right-to-left marks and an alignment to the left that overrides the style. It no longer writes a language into every run or cell margins into every table.
  - The lines above footnotes and endnotes keep their formatting.
  - Wrapped lines of lists line up with the first word when the file cancels a first-line indent in characters.
  - Balloons of formatting changes have the colour of the author's other changes, and margin marks keep off a heading with a border.
  - Merge to New Document and Merge to Printer gave an empty document. Merged letters now keep their tables, pictures and notes.
  - A page number format chosen in Insert > Page Numbers is now used and saved.
  - Styles that Quire adds to an opened file, such as those of a table of figures, are saved with it.
- **Lectern (presentations)**: PowerPoint parity, round 7 (Epic #972, fixes #973–#975, #977):
  - Embedded and linked files (OLE objects) stay in the presentation when their slide is edited, and show their preview picture.
  - Reflections, inner shadows, soft edges, blurs and text glows are kept when a slide is edited. They are not drawn yet.
  - Straight and custom connectors stay connectors when a slide is edited, and keep their theme effect.
  - EMF pictures with a border made of lines and curves are no longer covered by it, and the tops of tall letters are no longer cut off.
- **Ledger (spreadsheets)**: Excel parity, round 6 (Epic #965, fixes #966–#969, #971):
  - Saving keeps an empty workbook protection element, the zoom of every view, right-to-left sheets and the gridline colour. A newly protected sheet states only what differs from the defaults, and a protected sheet that does not mention objects lets them be edited, as Excel does.
  - On screens at 200%, columns of workbooks in DengXian and automatic rows in Microsoft YaHei and Trebuchet MS have Excel's size.
  - Round icons of icon sets are shaded, the labels of 3-D bar charts keep Excel's distance, and an edited chart keeps the colour and shadow of its title.
- **Quire (word processor)**: Word parity, round 6 (Epic #956, fixes #957–#960, #962):
  - Saving keeps automatic table widths, No Wrap and Hide End-of-Cell Mark of cells, and cell shading that only takes the shading of the style away.
  - Saving keeps the exact fonts of a run. It no longer adds SimSun and Times New Roman to runs that did not name them. Web-hidden text and bookmarks between paragraphs, rows and cells are kept as well.
  - Footnotes and endnotes keep the number in front of their text when the file is opened in Word.
  - Comment shading covers exactly the commented text, without gaps between words, and leaves list numbers out.
  - No piece of a margin mark shows between the lines of a header.
  - Large documents open and save in about half the time.
  - A mail merge with recipients left out no longer uses the data of the wrong ones, and an IF field keeps the merge field it compares.
- **Lectern (presentations)**: PowerPoint parity, round 6 (Epic #949, fixes #950–#955):
  - ActiveX controls stay live controls when their slide is edited, also when they are moved, resized or renamed. They were saved as pictures.
  - Pictures, video and audio nobody touched are no longer written a second time on each save.
  - Gradient fills are mirrored with flipped shapes.
  - Characters of distributed vertical text are no longer cut, and a line that starts with small text is as high as its largest text.
  - Tw Cen MT is shown in Arial where it is not installed, on Windows too.
- **Quire (word processor)**: The caret below tables, floating tables and wrapping in cells (Epic #943, fixes #944–#948):
  - A table inserted before a page break or at the end of a section has a paragraph below it on the same page. Double-click below a table that ends its page to start one there.
  - Clicks beside and below a table with text around it go to the text, not into the table.
  - Up and Down cross tables in headers, footers, footnotes and text boxes, and tables over three or more pages, row by row. Tables in footnotes are now shown.
  - Text in a cell wraps around a picture in it that is placed from the margin, and a picture in a cell stays where it was when it gets text wrapping.
  - Text above a floating table, or above a table with a picture that reaches higher, wraps around it.
  - Objects that may not overlap are kept apart in front of and behind text too, also when only one of the two forbids it, and by what they cover once turned.
- **Quire (word processor)**: Tables and text wrapping as in Word 2010 (Epic #932, fixes #933–#936, #938, #939):
  - A table always has a paragraph after it, so typing can go on below. A table inserted in the middle of text splits the text, and one inserted in a cell is nested in it.
  - Up and Down go through tall and centred cells line by line and out of the table. They no longer stop at the start of a wrapped line.
  - Enter at the start of a table that begins the document makes room above it, and Ctrl+Shift+Enter splits the table.
  - Clicks in nested tables, and to the right of a picture with text on both sides, land where they should.
  - Text above a picture's anchor wraps around the picture too, and a paragraph that moves to the next page wraps around its picture there.
  - Text in table cells wraps around pictures in the cell. Pictures that may not overlap are kept apart, and positions relative to a character, a line or the inside margin are followed.
  - Columns of an automatic table without stated widths are as wide as their contents.
- **Quire (word processor)**: Word parity round 5 (Epic #925, fixes #926–#928):
  - Saving keeps the document grid, so line spacing and table rows no longer shrink when Word opens the file.
  - Paragraph spacing set to 0 stays 0 instead of falling back to the style.
  - Table rows that start further in or end earlier keep their offset, and automatic cell widths are kept.
  - Character borders are drawn as one whole box, also around text that has no other formatting.
  - Shaded table cells and shaded text no longer show faint light lines.
  - Text effects of Word 2010 survive a save.
  - A phonetic guide wider than its text no longer overlaps the text beside it.
  - Rejecting an inserted paragraph no longer gives its formatting to the next one.
- **Ledger (spreadsheets)**: Excel parity round 5 (Epic #918, fixes #919–#924):
  - Excel 2010 opens workbooks that came without a theme again after Ledger saved them, and new workbooks have a valid theme.
  - Columns nobody resized keep their exact width in the file, and hidden columns keep the width they are shown at again.
  - Row heights on high-resolution screens and the height of the column headers match Excel, so sheets no longer drift up or down.
  - Gridlines and the shade over selected cells have Excel's colours. Printed gridlines are unchanged.
  - PivotTables: report filters have their shading and button, grand total columns are not bold in the light styles 15–21, and header text is no longer cut off beside an empty cell.
  - Permissions stored for a sheet that is not protected are kept when the sheet is edited.
- **Lectern (presentations)**: PowerPoint parity round 5 (Epic #911, fixes #912–#917):
  - Charts and SmartArt that nobody edited keep their parts unchanged when another object on the slide is edited. Copies on the same or another slide keep their full content too.
  - Edited scatter and bubble charts keep one colour per series, a numeric X axis, and fixed axis limits.
  - Pictures shown much smaller than they are, such as ActiveX control previews, no longer lose thin strokes.
  - An empty placeholder with the layout's own prompt has a thin solid frame, and text in Tw Cen MT is shown in Arial where the font is missing, as in PowerPoint.
- **Bundled CJK Fonts**: Bundled open-source SIL OFL CJK fonts via a verified fetch manifest (`cf6ebb8c`).
- **Build, Packaging & Docs**:
  - Added multi-distro Linux packaging, smoke tests, and repo publishing to the release workflow (`0e44dd80`), updated Linux/AUR maintainer email (`be828917`) and contact email (`875d3990`), and added a cross-platform download and installation guide (`05cd4c8f`).
  - Added low-risk, cross-editor sharing, and layout rules to `AGENTS.md` (`af50571d`), and restricted corpus audit workflow token permissions (`81d581f3`).

## [1.4.0] - 2026-12-24

### Added
- **Quire, Ledger and Lectern**: Functions that the editors share now look and work the same in each of them:
  - Insert Table: Lectern uses Quire's dialog, with AutoFit and a remembered size, and opens the first cell for typing.
  - Table Tools: the same style options, Delete, AutoFit, Split Cells and nine cell alignments in Quire and Lectern.
  - Zoom: one dialog with presets, a typed percentage and the fits that suit the editor.
  - Shapes: one gallery with the same shapes, connectors and arrows.
  - Drawing and Picture Tools: the same menus for fill, outline, dashes, effects, quick styles, corrections, rotation, order and Compress Pictures.
  - Selection pane: one pane with check boxes, Show All, Hide All, Rename and moving several objects at once. Ledger can now hide objects, and keeps this and the objects' names and order in the file.
  - Drawing toolbar: the same line, dash, arrow and shadow choices as the ribbon, with the current one checked. Arrows are also in the Shape Outline menu, and Ledger's toolbar has a line colour button.
  - Hyperlink: Quire can edit and remove a link; Lectern can link to a slide.
  - Lectern: Quire's Font dialog and line spacing menu, Paste Special, Delete All Comments and Reject All.
  - Quire: Delete, Previous and Next for comments.
- **Ledger (spreadsheets)**: Excel parity round 4 (Epic #900, fixes #901–#906):
  - Chart Tools: Drop Lines, High-Low Lines, Up/Down Bars, and chart templates (`.crtx`) to save and apply.
  - Review: Allow Users to Edit Ranges, with passwords, and Track Changes for the open workbook.
  - Data: Connections and Edit Links (change source, break link).
  - Drawing Tools: Edit Shape. Page Layout: Theme Effects.
- **Quire (documents)**: Word parity round 4 (Epic #892, fixes #893–#898):
  - References: Add Text, Next Footnote, Show Notes, Insert Table of Figures and Update Table.
  - Picture Tools: Corrections, Artistic Effects, Remove Background and Picture Layout.
  - Drawing Tools: Create Link lets text run on from one text box into another.
  - An Align menu on Page Layout, Picture Tools and Drawing Tools, with Distribute.

### Fixed
- **Lectern (presentations)**: Tab moves to the next table cell instead of typing a tab character; table borders stay on the table on screen; visiting a cell leaves nothing to undo.
- **Quire (documents)**: Hyperlink ScreenTips are read and saved; links that were just added are drawn in the link colour.
- **Quire (documents)**: Dashes and arrowheads of lines from older Word documents (VML) are shown, and arrowheads that were changed are saved.
- **Quire, Ledger and Lectern**: Every new shape gets a name of its own, such as "Rectangle 2".
- **Ledger (spreadsheets)**: Shapes that were just drawn show their shadow, glow and outline dashes before the workbook is reopened.
- **Ledger (spreadsheets)**: Excel parity round 4 (Epic #900):
  - Comments keep their place, size and rich text when a workbook is saved; new ones appear beside their cell.
  - PivotTable styles Light 15–28 look as in Excel 2010, and header text stays clear of the filter button.
  - Page Layout view shows separate sheets of paper and dims the pages with nothing to print.
  - On scaled displays, columns are as wide as Excel makes them there, so charts and shapes cover the same cells.
  - Changes to a chart that came with the file, such as its type, legend or colours, are saved.
  - Comments are saved correctly in files from other programs and in sheets with a header or footer picture.
  - Slicer buttons use the field's number format; formats such as `.0` keep the digits before the point.
- **Quire (documents)**: Word parity round 4 (Epic #892):
  - Comments that end between table rows, cells or paragraphs keep their range when saved.
  - Documents with linked text boxes open again, and the text fills each box.
  - Text moved with Track Changes on is saved as a move, not as a deletion and an insertion.
  - Text that does not fit in a text box is cut at its inner margins; crop marks stay behind headers.
  - Fonts that are not installed fall back to a serif face when the document says they are one.
  - Captions carry a number field, so Word can build and update tables of figures from them.
- **Lectern (presentations)**: PowerPoint parity round 4 (Epic #885, fixes #886–#891):
  - WordArt arches, circles and buttons follow the angle set in the file and keep their text size.
  - Paragraph tab stops are read, laid out and saved; text after a bullet lines up with its wrapped lines on every outline level.
  - Diagrams saved without a drawing size their text by their layout definition.
  - Chart titles, axes and legends use the text size set for the whole chart, or Office's 18 pt and 10 pt.
  - Extruded shapes seen obliquely are lit as in PowerPoint 2010.
- **Quire and Ledger**: Charts use the same text sizes; Quire charts measure text in points.
- **R1–R3 Cross-Suite Parity & Save Fixes**:
  - **Quire (documents)**: Word parity rounds 1–3 covering layout, pagination, and DOCX save fixes (Epics #787, #830, #866 / #816, #854, #883; `faba1f84`, `89485298`, `38c1946a`).
  - **Ledger (spreadsheets)**: Excel parity rounds 1–3 covering rendering, calculation, and XLSX save fixes (Epics #776, #842, #874 / #815, #864, #884; `e0070e86`, `6cd2c614`, `ba930a41`).
  - **Lectern (presentations)**: PowerPoint parity rounds 1–3 covering custom slide layouts/placeholders, rendering, and PPTX save fixes (Epics #800, #819, #855 / #817, #818, #853, #865; `63880d58`, `96feca5c`, `38f6e79d`, `ce71c25c`).

## [1.3.0] - 2026-12-22

### Fixed
- **Quire (documents)**: Word craft-diff rendering and layout parity fixes (Epic #751, fixes #752–#765 / #774; `0277f0d`).
- **Ledger (spreadsheets)**: Excel craft-diff rendering and feature parity fixes (Epic #736, fixes #737–#750 / #767; `4b8702c`) and follow-up craft-diff leftovers (#768–#772 / #775; `df6982b`).
- **Lectern (presentations)**: PowerPoint craft-diff rendering and feature parity fixes (Epic #721, fixes #722–#735 / #766; `158a454`), plus heavy, double, and compound underlines while editing text (#773; `27ba824`).
- **Cross-platform CI**: Fixed tests failing on macOS and Windows in release CI (#720; `ae32aee`).

### Maintenance
- Updated `.gitignore` (`9ddfe46`).

## [1.2.0] - 2026-12-20

### Added
- **MVC Architecture & MCP Agent Surface**:
  - Shared Model/Control foundation, document session, command bus, and MCP stdio/localhost agent surface (Epic #675 / #714; `b223640`).
  - Migrated Ledger (Epic #687 / #715; `be366e5`), Quire (Epic #695 / #716; `d2b63ef`), and Lectern (Epic #705 / #717; `6cbaa61`) commands to the Control layer.

### Performance
- **Ledger (spreadsheets)**: Sped up formula recalculation and fixed crash on long running totals (#719; `654f5e8`).

### Fixed
- **Tests & CI**: Fixed flaky widget and timing checks on `main` (#718; `6b7970b`).

### Documentation
- Added MVC architecture design docs (`87ed3ae`).

## [1.1.0] - 2026-12-17

### Added
- **MS Office 2010 UI & Toolbar Parity**: Resolved UI, toolbar actions, and key items parity gaps against MS Office 2010 (Epic #659 / #670; `7bc95c3`).

### Fixed
- **MS Office 2010 Round-2 Rendering Parity**: Fixed round-2 rendering parity issues across Quire, Ledger, and Lectern (Epic #644, #645–#657 / #658; `a9b1262`).
- **Toolbar Overflow Menu**: Showed overflow dropdown menu for hidden toolbar buttons (#671 / #673; `4e36627`).
- **Status Bar Layout**: Kept status bar view switcher and zoom control anchored right (#672 / #674; `db00274`).

## [1.0.0] - 2026-12-14

First 1.0.0 release of ATBOffice, completing Phase 14 full-suite parity, localization, auto-update, and performance optimization across Quire, Ledger, and Lectern.

### Added
- **Auto-Update**: Cross-platform GitHub Releases `latest.json` auto-update support (`5489f94`).
- **Localization (i18n)**:
  - Follow-system language option as default (`d8ffc0e`).
  - Completed Spanish (`es`) and Russian (`ru`) locale catalogs (`55ba9dd`), plus localized Qt standard buttons, action labels, and unwrapped UI strings (`751bbfa`).
- **Format Painter and fonts (#562)**: Double-clicking Format Painter keeps it on until Esc or another click in Quire, Ledger and Lectern; the font boxes list the installed fonts (`dec74fa`).

### Performance
- **Quire (writer)**: Incremental tail-splice pagination and cached resolved paragraph properties (`d441f1e`).

### Fixed
- **Shell & UI (Epic #554 / #627)**:
  - Unified `Help -> About ATBOffice` dialog across all windows (`16e9db2`).
  - A failed open leaves no empty window and an already-open file is brought forward (#555); autosave drafts are serialized off the UI thread and renamed into place (#556); each shortcut has one meaning per editor and Ledger gets Excel's fill/insert/unhide keys (#557); every swallowed exception is logged or explained (#558); dropped files open in their own editor and the Open dialog lists every type (#559); dialogs follow the theme, a theme change reaches every window, each editor has its own default save format, and open errors are translated (#560); update checks run one at a time, a version can be skipped, and no release is not an error (#561).
- **Quire (documents)**:
  - Mixed text-and-image layout and object interaction (Epic #563 / #628; `afd6b70`).
  - DOCX drawing fidelity and rich clipboard (Epic #570 / #629; `059d42f`).
  - Formatting commands, toolbar state, and navigation (Epic #576 / #632; `60cd607`).
- **Ledger (spreadsheets)**:
  - Data correctness, undo, and file round-trip (Epic #586 / #630; `0142136`).
  - Editing, navigation, sheets, and commands (Epic #596 / #641; `bafb792`).
- **Lectern (presentations)**:
  - Data safety, view routing, and command correctness (Epic #609 / #631; `035b382`).
  - Slide, shape, and text editing parity (Epic #618 / #643; `e99456d`).
- **Cross-Suite Rendering Parity**:
  - MS Office 2010 rendering parity across Quire, Ledger, and Lectern (Epic #633 / #642; `d8e286d`).

### Documentation & Maintenance
- Added Phase 14 UI entry-point audit and GitHub Epic map (`f439265`) and ignored `.claude` cache (`ab6d534`).

## [0.9.0] - 2026-12-09

### Added
- **Apple Modern HIG Theme & HiDPI**: Added Apple Modern HIG theme, HiDPI icons, and anti-overflow layout refactor (#497; `278f639`).
- **Stage 0 Hardening**: Crash fixes, data integrity, and shared core hardening (Epic #498 / #548; `0d4970e`).
- **Quire (Stage 1)**: Deep editing, wrapping, tables, review, layout parity, Table AutoFormat, endnotes, HTML paste, and mail-merge blocks (Epic #512 / #549, #550; `6a68bfc`, `8ad724a`).
- **Ledger (Stage 2)**: Formula integrity, editing, charts, floating objects, data tools, sheet/workbook protection, and undo parity (Epic #523 / #551; `eb3a7a9`).
- **Lectern (Stage 3)**: Industrial-grade PowerPoint parity across views, rendering, animations, and round-trip (Epic #533 / #552; `61d2f99`).
- **DrawingML & Suite Settings (Stage 4)**: DrawingML/EMF fidelity, global settings wiring, and UI honesty (Epic #542 / #553; `787d4b4`).
- **Build & Packaging**: Added Mac App Store `.pkg` packaging to the macOS release workflow (`ba7e133`).

### Fixed
- Isolated default theme settings and set classic style in Lectern toolbar tests (`841d45f`), plus theme/options/ribbon parity polish (`ace10ca`).

## [0.8.0] - 2026-12-06

### Added
- **Theme & UI Settings**:
  - Unified Luna and Suite theme dialogs into a single settings dialog (#493 / #494; `c125b77`).
  - Decoupled theme color palette from UI layout style (#495 / #496; `08647d0`).
- **QA & Visual Diff Tooling**:
  - Added DOCX/XLSX/PPTX editing action QA suites and fixed discovered feature and round-trip gaps (`f3fa04c`).
  - Added `big_files` visual diff runner (`33342fe`) and English UI screenshot capture script with preview images (`461a1bc`).

### Fixed
- **Rendering & Parity**:
  - Unified unhinted paint metrics and Helvetica fallback on Windows in Quire (`f37b8a6`).
  - Aligned PPTX/DOCX/XLSX rendering parity (`33342fe`).
  - Polished English UI rendering for screenshots and hardened capture isolation (`04b0769`).

### Documentation
- Split README into English default and Simplified Chinese (`cd266b2`), added bilingual English/Chinese `CONTRIBUTING` and `LICENSE-COMMERCIAL` (`5b817d9`), and moved secondary bilingual docs into `docs/` with updated relative links (`c2bec6d`).

### Maintenance
- Replaced removed legacy docs with generated fixtures and synced `expectations.json` (`5e3d794`), updated `pageSetup` menu visibility test (`657c7a4`), and ignored invalid doc fixtures (`94a9de0`).

## [0.7.0] - 2026-12-02

### Fixed
- **Quire (documents)**:
  - Unified caret, screen DPI, and line visual geometry (Epic #470 / #489, fixes #471, #472, #473, #474; `9734929`).
  - Improved header/footer layout, style inheritance, and paragraph decoration parity (Epic #475 / #490, fixes #476, #477, #478, #479; `0ec53d7`).
  - Improved table rendering fidelity and multi-section pagination parity (Epic #480 / #491, fixes #481, #482, #483; `8223d91`).
  - Improved advanced OOXML layout and visual polish parity (Epic #484 / #492, fixes #485, #486, #487, #488; `4fb1539`).
- **UI**:
  - Made the suite "Classic" theme card apply Luna blue (`a003a68`).
  - Synced toolbar context-menu visibility and expanded grip drag area (`c6f703e`).

## [0.6.0] - 2026-11-30

### Added
- **IME & Editor Interactions**: Added full-suite native IME support across Quire, Ledger, and Lectern, and fixed P0 editor interaction issues (`86e6174`).

### Documentation
- Added README screenshots (`37cb7de`) and updated GitHub issue templates (`99f5319`, `045e9ac`).

### Changed
- Adopted AGPLv3 + commercial dual-licensing with CLA and SPDX headers across the repository (`687d7dc`).

## [0.5.0] - 2026-11-29

### Added
- **Branding**: Added ATBOffice app icon and cross-platform packaging assets (`cf98d64`).

### Performance
- **Quire (writer)**:
  - Optimized DOCX reader XML tag/attribute lookups and single-pass parsing (`3679fce`).
  - Optimized layout engine and added incremental page-splice pagination (`706e4a7`).
  - Optimized canvas scrolling, $O(\log N)$ paint/hover hit-testing, and lazy navigation dock (`84e213a`).
  - Added incremental typing repagination, $O(1)$ `pos_to_canvas`, and $O(1)$ undo/ruler sync (`3c9e295`).

### Fixed
- **Platform (macOS)**: Guarded macOS toolbar handle hover against `SizeAllCursor` `SIGTRAP` crash (`703ff1a`).
- **Quire (writer)**: Improved DOCX layout parity with floating headers/footers, CJK justification, exact baseline alignment, kinsoku line breaking, and tab alignment (`14a7bc1`).

### Maintenance
- Ignored large test files in `.gitignore` (`4a3311a`).
- Exercised `CaretController` local fallback index in tests (`b4567ba`) and switched writer performance tests to CPU `process_time` budgets for `pytest-xdist` stability (`e69db93`).

## [0.4.0] - 2026-11-28

### Fixed
- **Cross-platform tests**: Fixed Windows path serialization and CRLF fixture hash failures by adding `.gitattributes` and normalizing paths/line endings in doc diff and corpus runner tests (`ce9d401`).

### Maintenance
- Updated macOS release workflow runner configuration for latest macOS builds (`3c9beee`).

## [0.3.0] - 2026-11-28

This release delivers Phase 12 robustness and parity waves, the lazy Paper 2016 Ribbon engine, and Phase 13 features including the constrained Solver engine, offline WordNet thesaurus/Research task pane, Draw Table/Eraser tools, and floating object formatting.

### Added

#### Suite and UI
- Lazy Paper 2016 Ribbon engine with declarative specs for Quire, Ledger, and Lectern (`13d816a`), plus contextual task pane auto-follow (`RB.follow`) across editors (`f9ad84f`).
- Shared `SuiteResearchPane` for Ledger and Lectern with offline WordNet thesaurus engine and i18n support (`ff61980`, `a8f1c0b`).
- Unified Qt `fault_guard` and owned timer teardown in core (`df5641f`).

#### Quire (documents)
- Floating object commands and `FormatObjectDialog` (`83b2bbe`).
- Interactive Draw Table pencil and Eraser canvas tools (`c853ca5`).

#### Ledger (spreadsheets)
- Constrained Solver engine (`6962bc1`), Luna 2003 Solver dialogs (`d288bcb`), menu/ribbon/undo/i18n wiring (`b7d68b9`), Sensitivity and Limits reports, multi-report UI, and XLSX `definedNames` persistence (`295949d`).
- `ENCODEURL`, offline `FILTERXML`/`EUROCONVERT`, and 520-function parity gate (`4a06adc`).
- Fixed-Width split ruler, PivotChart sync, and conditional formatting E2E verification (`c0b2dd4`).

#### Lectern (presentations)
- Handout Master and Notes Master views, printing, and PPTX round-trip support (`2de2c7f`).

### Fixed
- **Quire**: Undoable `insert_shape`, cached numbering lookup on keystrokes (`e224b13`), document-wide undo and unique shape IDs for floating object operations (`40c3c46`), serialization of newly added shapes, pictures, and comments, `_em_char_cache` key fix (`0c9b10b`), and `insertComment` tooltip (`40ee35c`).
- **Ledger**: Undoable object layer and comments, event guards, XLSX comment round-trip (`7c6732e`), stale comment VML/`legacyDrawing` cleanup on delete (`99b4feb`), scrollbar/scroll-range/SheetTabBar alignment (`6be98bb`, `638ecd7`), and Solver dialog state/worker/reference parsing fixes (`83262b1`, `55871c5`, `b89973c`).
- **Lectern**: `PresentationHistory` timer guards, `SlideScene` mouse lifecycle (`c5a0ad4`), and timer stop exception logging (`fd1b215`).
- **Stability & Robustness**: Repaired 4 broken lazy imports with AST import integrity test (`2a35bb4`), completed undo snapshots, `fault_guard` coverage, timer logging, i18n (`246bc48`), and hardened ribbon toolbar-mode guard and `safe_single_shot` (`c582f2d`).
- **Audit & Testing**: Exempted `reference_limitation` in strict diff gate (`40ee35c`), isolated `QSettings` per pytest xdist worker (`556ddc6`, `de9cf80`), and added cross-editor robustness/roundtrip gates (`cba6c48`, `70ab305`, `64fc82b`).

### Changed
- Addressed Phase 12 Wave 2 review findings on scroll extent, theme tokens, and gate deduplication (`481f509`), plus Phase 12/13A/13B/13C design specs, plans, and audit reports.

## [0.2.0] - 2026-11-25

First tagged release of ATBOffice, a Python 3.12 / PySide6 office suite with three
Office 2003-style applications: **Quire** (documents), **Ledger** (spreadsheets) and
**Lectern** (presentations), launched from a shared Start Center. This release covers
all work from the initial scaffold through Phase 11.

### Added

#### Suite and shell
- Start Center with recent files, drag-and-drop opening, template gallery, themed
  cards, document previews and licence notices.
- Window manager with per-module windows, launcher lifecycle and CLI subcommands
  (`atboffice`, `atboffice-quire`, `atboffice-ledger`, `atboffice-lectern`).
- macOS native menu bar with Finder double-click opening, and the full Office 2003
  menu set (Insert, Format, Tools, Table, Data, Slide Show).
- Office 2003 Luna blue/silver themes, a native 16×16 vector icon engine, declarative
  toolbars with split and drop-down buttons, toolbar customization.
- `ActionRegistry` command bus shared by toolbars, menus and shortcuts.
- Right-hand task panes, 24-item Office Clipboard (including images), Tell Me command
  palette, Find & Replace, Options dialog with live theme preview, undo drop-downs.
- Shared Clipart library, WordArt gallery (30 styles with Bézier warping), Scout
  desktop assistant and a background update checker backed by GitHub Releases.
- Print preview with unified page geometry for all three modules, and vector PDF export.
- Localization into 7 languages with dynamic retranslation.
- Template registry with 10 Quire, 8 Ledger and 4 Lectern built-in templates.

#### File formats
- Lossless OPC package engine with strict schema ordering and part-level byte fidelity.
- ECMA-376 Agile and Standard AES encryption and decryption.
- DOCX/DOCM, XLSX/XLSM and PPTX/PPSX/POTX reading and lossless saving.
- Excel 97-2003 (`.xls`) read-only import, XML Spreadsheet 2003 read/write, CSV import
  wizard with encoding detection.
- Markdown (with image ZIP), RTF and HTML import/export for Quire.
- Pure-Python WMF/EMF parser and renderer.
- OLE compound document detection with clear guidance for encrypted and legacy files.

#### Quire (documents)
- Document object model, line-portion layout with East Asian grid snapping, multi-page
  pagination with widow/orphan control, and caret/selection editing on a page canvas.
- Complex tables with merged cells, nested tables, cell margins and borders.
- Floating pictures and shapes with text wrapping, linked text boxes, DrawingML shapes,
  charts and SmartArt on the page.
- Fields and table of contents, footnotes, headers and footers, multi-level numbering.
- Track changes and comments, Office Math (OMML), mail merge wizard, AutoCorrect and
  spell checking, Word Count.
- Interactive rulers, view modes (Outline, Web, Reading, Full Screen) and navigation pane.
- Classic Font, Paragraph, Page Setup, Bullets and Numbering, Table Properties, Borders
  and Shading, Columns and Tabs dialogs.

#### Ledger (spreadsheets)
- Formula lexer and Pratt parser, dependency graph recalculation with cycle detection
  and iterative calculation, cross-sheet references, 519 worksheet functions including
  dynamic arrays and structured references.
- Virtualized self-drawn grid, in-cell editing with formula bar, AutoFill, frozen panes,
  split windows, outlining, zoom and page-break preview.
- Format Cells dialog, number formats, in-cell rich text, conditional formatting (data
  bars, color scales, icon sets) and data validation with invalid-data circles.
- AutoFilter with searchable checkbox lists, custom filters, multi-column sort, Excel
  tables and table styles, Paste Special with operations and transpose.
- Chart Wizard and chart rendering, PivotTables with a field list task pane, Goal Seek,
  formula auditing arrows, Evaluate Formula and Watch Window, Text to Columns.
- Floating object layer for drawings, pictures and comments.

#### Lectern (presentations)
- Presentation model with masters, 21 layouts and 15 design themes, and placeholder
  inheritance.
- Interactive vector canvas with transform handles, in-place rich text editing and
  AutoFit, connectors, custom geometry and PowerPoint table styles.
- Normal, Slide Sorter, Notes and Master views; slide comments.
- Slide show engine with 58 transitions, 50+ custom animations, presenter view, ink
  and laser pointer, rehearsal timings and live previews.
- IntelliArt (26 SmartArt layouts) with outline pane sync, DrawingML charts including
  3D column charts, media placeholders, background formatting dialog.

#### Tooling
- Cross-platform Nuitka packaging scripts and a tag-driven GitHub Actions release
  workflow producing a macOS ARM64 DMG, a Linux x86_64 AppImage and a Windows x64
  portable ZIP.
- Real-world document corpora, round-trip and loss-audit regression suites, and a
  dual-engine visual rendering comparison against the reference implementation.

### Fixed
- Many rendering parity fixes across all three modules against real Word, Excel and
  PowerPoint documents (fonts and metrics, list numbering, table geometry, chart fills,
  theme colors, picture cropping, text wrapping and column flow).
- Stability fixes for window close use-after-free crashes, event loop re-entrancy,
  macOS cursor crashes, focus theft and null-cell formatting crashes.
- Data safety fixes for 0-byte saves, failed saves on close, XLSX/XLSM save loss and
  false-success file opens; the crash recovery service now starts reliably.
- Wired previously disconnected dialogs and toolbar actions in Quire, Ledger and Lectern,
  and removed double-firing between the menu bar and the action registry.
- Lossless saving: XLSX keeps shared formulas, styles, hidden sheets and workbook
  settings; DOCX keeps comments, footnotes, endnotes and style definitions; PPTX keeps
  slide ids so sections and custom shows still resolve.
- One bounded undo history per document in Quire, Ledger and Lectern.
- The English interface now works throughout, the Luna palette is applied
  consistently, and a round of visible UI bugs is fixed.
- Saves and background threads are hardened, and test-only code paths are removed
  from the shipped application.
- Hardened package handling: a safe XML parser (no network access or entity
  expansion) and refusal of zip bombs.

### Changed
- All OOXML code now uses lxml, and file encryption uses `msoffcrypto-tool`.
- Release builds install the project's declared dependencies, so `.xls` import and
  the update checker work in packaged apps. `packaging` is now a declared runtime
  dependency.
- Release artifact names drop the tag's `v` prefix (`ATBOffice-0.2.0-…`).

[Unreleased]: https://github.com/aitobox/ATBOffice/compare/v1.9.0...HEAD
[1.9.0]: https://github.com/aitobox/ATBOffice/compare/v1.8.0...v1.9.0
[1.8.0]: https://github.com/aitobox/ATBOffice/compare/v1.7.0...v1.8.0
[1.7.0]: https://github.com/aitobox/ATBOffice/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/aitobox/ATBOffice/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/aitobox/ATBOffice/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/aitobox/ATBOffice/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/aitobox/ATBOffice/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/aitobox/ATBOffice/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/aitobox/ATBOffice/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/aitobox/ATBOffice/compare/v0.9.0...v1.0.0
[0.9.0]: https://github.com/aitobox/ATBOffice/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/aitobox/ATBOffice/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/aitobox/ATBOffice/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/aitobox/ATBOffice/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/aitobox/ATBOffice/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/aitobox/ATBOffice/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/aitobox/ATBOffice/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/aitobox/ATBOffice/releases/tag/v0.2.0
