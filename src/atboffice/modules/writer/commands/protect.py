# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.protect.*``: Mark as Final and Restrict Editing (#961)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import CommandSpec, ProtectedError
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands._common import quire
from atboffice.modules.writer.commands.session import WRITER
from atboffice.modules.writer.models import protection


@dataclass
class MarkFinalParams:
    """``final`` marks the document as final, which stops editing; false takes the mark off."""

    final: bool = True


@dataclass
class RestrictEditingParams:
    """``read_only`` allows no changes to the document; false allows them again."""

    read_only: bool = True


def mark_final(session: DocumentSession, params: MarkFinalParams) -> dict[str, Any]:
    q = quire(session)

    def mutate() -> bool:
        if protection.is_marked_final(q.document) == params.final:
            return False
        protection.set_marked_final(q.document, params.final)
        return True

    q.edit(mutate, "标记为最终状态")
    return {"final": protection.is_marked_final(q.document)}


def restrict_editing(session: DocumentSession, params: RestrictEditingParams) -> dict[str, Any]:
    q = quire(session)
    if protection.has_password(q.document):
        raise ProtectedError(safe_tr("此文档的编辑限制设有密码，请在 Microsoft Word 中更改。"))

    def mutate() -> bool:
        if protection.is_read_only(q.document) == params.read_only:
            return False
        protection.set_read_only(q.document, params.read_only)
        return True

    q.edit(mutate, "限制编辑")
    return {"read_only": protection.is_read_only(q.document)}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="quire.protect.mark_final",
            label="标记为最终状态",
            run=mark_final,
            params_model=MarkFinalParams,
            kind=WRITER,
            summary="Mark the document as final, which stops editing, or take the mark off.",
            scope="settings",
            when_protected=True,
        ),
        CommandSpec(
            name="quire.protect.restrict_editing",
            label="限制编辑",
            run=restrict_editing,
            params_model=RestrictEditingParams,
            kind=WRITER,
            summary="Make the document read-only for people and agents, or allow changes again.",
            scope="settings",
            when_protected=True,
        ),
    ]
