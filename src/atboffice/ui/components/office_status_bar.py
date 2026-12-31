# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The status bar shared by Quire, Ledger and Lectern.

It keeps the Office 2003 layout: a message area that stretches on the left and
sunken fields on the right. Colors come from the active theme's style sheet
(``QStatusBar`` in :mod:`atboffice.ui.styles.luna_2003`), so the bar follows
theme changes like the rest of the window.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSlider,
    QStatusBar,
    QToolButton,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.ui.icons import get_office_icon

#: Raised field look of Office 2003: light edge on the left, shadow on the right.
_FIELD_STYLE = (
    'QLabel[statusField="true"] { padding: 2px 8px; '
    "border-left: 1px solid rgba(255, 255, 255, 160); "
    "border-right: 1px solid rgba(0, 0, 0, 50); }"
)


class _ClickableStatusLabel(QLabel):
    """Status bar field label that triggers a callback on left-click."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._on_click: Callable[[], None] | None = None
        #: Wanted width; None for a permanent field, which is never narrowed.
        self.yielding_width: int | None = None

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        if self.yielding_width is None:
            return hint
        return QSize(max(hint.width(), self.yielding_width), hint.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        # A field on the message side gives way in a crowded bar, so the view buttons
        # and the zoom control keep their size and place (#672).
        hint = super().minimumSizeHint()
        return hint if self.yielding_width is None else QSize(0, hint.height())

    def set_on_click(self, callback: Callable[[], None] | None) -> None:
        self._on_click = callback
        if callback is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._on_click is not None:
            self._on_click()
            event.accept()
            return
        super().mousePressEvent(event)


class StatusBarZoomControl(QWidget):
    """Office 2010 style status bar zoom slider with -, slider, +, and % button."""

    zoom_changed = Signal(float)
    zoom_dialog_requested = Signal()
    #: The "fit slide to current window" button right of the percentage (PowerPoint).
    fit_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        min_pct: int = 10,
        max_pct: int = 400,
        step_pct: int = 10,
        fit_button: bool = False,
    ) -> None:
        super().__init__(parent)
        self._min_pct = max(5, min_pct)
        self._max_pct = max(self._min_pct, max_pct)
        self._step_pct = max(1, step_pct)
        self._syncing = False

        self.setObjectName("statusZoomControl")
        # Fixed width: when a temporary message hides the stretching message
        # area, a Preferred control would soak up the spare width and drift
        # toward the centre of the bar (issue #672).
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 2, 0)
        layout.setSpacing(2)

        self.btn_zoom_out = QToolButton(self)
        self.btn_zoom_out.setObjectName("statusZoomOut")
        self.btn_zoom_out.setText("-")
        self.btn_zoom_out.setAutoRaise(True)
        self.btn_zoom_out.setFixedSize(18, 20)
        self.btn_zoom_out.clicked.connect(lambda: self.step_zoom(-self._step_pct))
        layout.addWidget(self.btn_zoom_out)

        self.slider = QSlider(Qt.Orientation.Horizontal, self)
        self.slider.setObjectName("statusZoomSlider")
        self.slider.setRange(self._min_pct, self._max_pct)
        self.slider.setSingleStep(self._step_pct)
        self.slider.setPageStep(self._step_pct * 2)
        self.slider.setValue(100)
        self.slider.setFixedWidth(84)
        self.slider.setFixedHeight(18)
        self.slider.valueChanged.connect(self._on_slider_changed)
        layout.addWidget(self.slider)

        self.btn_zoom_in = QToolButton(self)
        self.btn_zoom_in.setObjectName("statusZoomIn")
        self.btn_zoom_in.setText("+")
        self.btn_zoom_in.setAutoRaise(True)
        self.btn_zoom_in.setFixedSize(18, 20)
        self.btn_zoom_in.clicked.connect(lambda: self.step_zoom(self._step_pct))
        layout.addWidget(self.btn_zoom_in)

        self.btn_percent = QToolButton(self)
        self.btn_percent.setObjectName("statusZoomPercent")
        self.btn_percent.setText("100%")
        self.btn_percent.setAutoRaise(True)
        self.btn_percent.setMinimumWidth(42)
        self.btn_percent.setFixedHeight(20)
        self.btn_percent.clicked.connect(self.zoom_dialog_requested.emit)
        layout.addWidget(self.btn_percent)

        self.btn_fit: QToolButton | None = None
        if fit_button:
            self.btn_fit = QToolButton(self)
            self.btn_fit.setObjectName("statusZoomFit")
            self.btn_fit.setAutoRaise(True)
            self.btn_fit.setFixedSize(22, 20)
            icon = get_office_icon("autofit")
            if icon.isNull():
                self.btn_fit.setText("⤢")
            else:
                self.btn_fit.setIcon(icon)
            self.btn_fit.clicked.connect(self.fit_requested.emit)
            layout.addWidget(self.btn_fit)

        self.retranslate_ui()

    def minimumSizeHint(self) -> QSize:
        """As wide as it wants to be: a crowded bar must not squeeze the percentage.

        Otherwise the control widens as soon as a message hides the other fields, and
        the controls right of the message move (#672; macOS's wider font crowds the bar).
        """
        return self.sizeHint()

    def zoom(self) -> float:
        """Return the current zoom scale as a float (e.g. 1.0 == 100%)."""
        return self.slider.value() / 100.0

    def step_zoom(self, delta_pct: int) -> None:
        """Adjust zoom by delta_pct percentage points."""
        target = max(self._min_pct, min(self._max_pct, self.slider.value() + delta_pct))
        self.slider.setValue(target)

    def set_zoom(self, zoom: float) -> None:
        """Update displayed slider and percentage without emitting zoom_changed."""
        pct = max(self._min_pct, min(self._max_pct, int(round(zoom * 100))))
        if self.slider.value() == pct and self.btn_percent.text() == f"{pct}%":
            return
        self._syncing = True
        try:
            self.slider.setValue(pct)
            self.btn_percent.setText(f"{pct}%")
        finally:
            self._syncing = False

    def _on_slider_changed(self, value: int) -> None:
        self.btn_percent.setText(f"{value}%")
        if not self._syncing:
            self.zoom_changed.emit(value / 100.0)

    def retranslate_ui(self) -> None:
        """Refresh localized tooltips for the zoom buttons."""
        self.btn_zoom_out.setToolTip(safe_tr("缩小"))
        self.btn_zoom_in.setToolTip(safe_tr("放大"))
        self.btn_percent.setToolTip(safe_tr("显示比例"))
        self.slider.setToolTip(safe_tr("显示比例"))
        if getattr(self, "btn_fit", None) is not None:
            self.btn_fit.setToolTip(safe_tr("缩放至合适尺寸"))
            self.btn_fit.setAccessibleName(safe_tr("缩放至合适尺寸"))


class OfficeStatusBar(QStatusBar):
    """A message area plus named fields, view switcher buttons, and zoom slider."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizeGripEnabled(False)
        self.setMinimumHeight(26)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(_FIELD_STYLE)
        self._fields: dict[str, QLabel] = {}
        self.view_buttons: dict[str, QToolButton] = {}
        self.view_group: QWidget | None = None
        self.zoom_control: StatusBarZoomControl | None = None
        #: Widgets of the message side; Qt numbers the permanent ones after them.
        self._message_side: list[QWidget] = []
        self.lbl_message = QLabel(self)
        self.lbl_message.setMinimumWidth(0)
        self.addWidget(self.lbl_message, 1)

    def addWidget(self, widget: QWidget, stretch: int = 0) -> None:  # noqa: N802
        self._message_side.append(widget)
        super().addWidget(widget, stretch)

    def insertWidget(self, index: int, widget: QWidget, stretch: int = 0) -> int:  # noqa: N802
        self._message_side.append(widget)
        return super().insertWidget(index, widget, stretch)

    def removeWidget(self, widget: QWidget) -> None:  # noqa: N802
        if widget in self._message_side:
            self._message_side.remove(widget)
        super().removeWidget(widget)

    def add_leading_permanent(self, widget: QWidget) -> None:
        """Add a permanent widget left of the others, which stay where they are."""
        self.insertPermanentWidget(len(self._message_side), widget, 0)

    def add_field(
        self,
        key: str,
        text: str = "",
        *,
        min_width: int = 0,
        permanent: bool = False,
        align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft,
        on_click: Callable[[], None] | None = None,
        tooltip: str | None = None,
    ) -> QLabel:
        """Add a field; permanent fields sit at the right and survive messages."""
        label = _ClickableStatusLabel(text, self)
        label.setProperty("statusField", True)
        label.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        if permanent:
            if min_width:
                label.setMinimumWidth(min_width)
        else:
            label.yielding_width = min_width
        if on_click is not None:
            label.set_on_click(on_click)
        if tooltip:
            label.setProperty("tr_tip", tooltip)
            label.setToolTip(safe_tr(tooltip))
        if permanent:
            self.addPermanentWidget(label, 0)
        else:
            self.addWidget(label, 0)
        self._fields[key] = label
        return label

    def add_view_buttons(
        self,
        buttons: list[tuple[str, str, str, Callable[[], None], bool]],
    ) -> dict[str, QToolButton]:
        """Add permanent compact view-mode buttons `(key, icon, tip, handler, checkable)`."""
        container = QWidget(self)
        container.setObjectName("statusViewButtons")
        layout = QHBoxLayout(container)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(2)
        for key, icon_name, tip, handler, checkable in buttons:
            btn = QToolButton(container)
            btn.setObjectName(f"statusViewBtn_{key}")
            btn.setIcon(get_office_icon(icon_name, size=16))
            btn.setIconSize(QSize(16, 16))
            btn.setFixedSize(24, 22)
            btn.setProperty("tr_tip", tip)
            btn.setToolTip(safe_tr(tip))
            btn.setCheckable(checkable)
            btn.setAutoRaise(True)
            btn.clicked.connect(handler)
            layout.addWidget(btn)
            self.view_buttons[key] = btn
        self.set_view_group(container)
        return self.view_buttons

    def set_view_group(self, container: QWidget) -> None:
        """Add `container` as the permanent, fixed-width view switcher at the right.

        Editors that build their own view buttons pass their container here so it
        stays anchored next to the zoom control while messages come and go.
        """
        container.setObjectName("statusViewButtons")
        container.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.view_group = container
        self.addPermanentWidget(container, 0)

    def add_zoom_control(
        self,
        *,
        min_pct: int = 10,
        max_pct: int = 400,
        step_pct: int = 10,
        fit_button: bool = False,
    ) -> StatusBarZoomControl:
        """Add the permanent status-bar zoom slider and % dialog trigger."""
        ctrl = StatusBarZoomControl(
            self, min_pct=min_pct, max_pct=max_pct, step_pct=step_pct, fit_button=fit_button
        )
        self.zoom_control = ctrl
        self.addPermanentWidget(ctrl, 0)
        return ctrl

    def field(self, key: str) -> QLabel | None:
        return self._fields.get(key)

    def set_field(self, key: str, text: str) -> None:
        label = self._fields.get(key)
        if label is not None and label.text() != text:
            label.setText(text)

    def set_message(self, message: str) -> None:
        """Set the lasting text of the message area (temporary messages use showMessage)."""
        self.lbl_message.setText(message)

    def retranslate_ui(self) -> None:
        """Refresh localized tooltips on view buttons, fields, and zoom controls."""
        for label in self._fields.values():
            tip = label.property("tr_tip")
            if tip:
                label.setToolTip(safe_tr(str(tip)))
        for btn in self.view_buttons.values():
            tip = btn.property("tr_tip")
            if tip:
                btn.setToolTip(safe_tr(str(tip)))
        if self.zoom_control is not None:
            self.zoom_control.retranslate_ui()
