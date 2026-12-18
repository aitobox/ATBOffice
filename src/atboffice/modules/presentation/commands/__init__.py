# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern's controller: the document session, undo recording and commands (#705).

Nothing in this package imports ``PySide6.QtWidgets``, ``atboffice.ui`` or a
Lectern view, so a deck can be edited headless through the command bus.
"""
