# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Central document template registry and metadata models."""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


def _build_ignoring_window(build: Callable[[str], Any], template_id: str, win: Any = None) -> Any:
    """Built-in builders make the document from the template ID alone."""
    return build(template_id)


def _src(text: str) -> str:
    """Mark zh-CN source text: names are stored untranslated and shown via ``safe_tr``
    so they follow every language switch."""
    return text


@dataclass
class TemplateInfo:
    """Metadata describing a document template for Quire, Ledger, or Lectern."""

    id: str
    name: str
    app: str  # "quire", "ledger", or "lectern"
    category: str
    icon: str = "📄"
    builder: Callable[[Any], Any] | None = None
    description: str = ""
    sample_path: str | None = None


class TemplateRegistry:
    """Central singleton managing template definitions across all applications."""

    _instance: TemplateRegistry | None = None

    def __init__(self) -> None:
        """Initialize empty template registry and load built-in templates."""
        self._templates: dict[tuple[str, str], TemplateInfo] = {}
        self.register_builtin_templates()

    @classmethod
    def get_instance(cls) -> TemplateRegistry:
        """Return the global TemplateRegistry singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for clean unit testing)."""
        cls._instance = None

    def clear(self) -> None:
        """Remove all registered templates."""
        self._templates.clear()

    def register(self, template: TemplateInfo) -> None:
        """Register a new template or overwrite an existing one with same (app, id)."""
        key = (template.app.lower(), template.id)
        self._templates[key] = template
        logger.debug("Registered template: %s for %s", template.id, template.app)

    def unregister(self, template_id: str, app: str | None = None) -> bool:
        """Unregister a template by id and optional app.

        Returns:
            True if one or more templates were removed, False otherwise.
        """
        removed = False
        if app is not None:
            key = (app.lower(), template_id)
            if key in self._templates:
                del self._templates[key]
                removed = True
        else:
            keys_to_remove = [k for k in self._templates if k[1] == template_id]
            for k in keys_to_remove:
                del self._templates[k]
                removed = True
        return removed

    def get(self, template_id: str, app: str | None = None) -> TemplateInfo | None:
        """Retrieve a template by id and optional app."""
        if app is not None:
            return self._templates.get((app.lower(), template_id))

        # If app is omitted, search across apps
        for (_, tid), tpl in self._templates.items():
            if tid == template_id:
                return tpl
        return None

    def list_templates(
        self, app: str | None = None, category: str | None = None
    ) -> list[TemplateInfo]:
        """List templates matching optional app and category filters."""
        result: list[TemplateInfo] = []
        for (a, _), tpl in self._templates.items():
            if app is not None and a != app.lower():
                continue
            if category is not None and tpl.category != category:
                continue
            result.append(tpl)
        return result

    def list_categories(self, app: str | None = None) -> list[str]:
        """Return distinct category names for the given app (or all apps)."""
        cats: set[str] = set()
        for (a, _), tpl in self._templates.items():
            if app is not None and a != app.lower():
                continue
            if tpl.category:
                cats.add(tpl.category)
        return sorted(cats)

    def register_builtin_templates(self) -> None:
        """Register the 22 canonical built-in templates from .vibeoffice."""
        # 1. Quire templates (10)
        quire_items = [
            (
                "letter",
                _src("当代信函"),
                _src("信函与传真"),
                "✉️",
                _src("包含公司抬头与日期格式的正式商业信函"),
            ),
            (
                "memo",
                _src("专业备忘录"),
                _src("备忘录"),
                "📝",
                _src("标准企业内部备忘录格式"),
            ),
            (
                "fax",
                _src("优雅传真"),
                _src("信函与传真"),
                "📠",
                _src("经典传真封面与内容排版"),
            ),
            (
                "resume",
                _src("个人简历"),
                _src("其它文档"),
                "👤",
                _src("清晰专业的求职履历布局"),
            ),
            (
                "report",
                _src("专业业务报告"),
                _src("报告"),
                "📊",
                _src("带有标题、目录与段落样式的正式报告"),
            ),
            (
                "agenda",
                _src("会议议程"),
                _src("其它文档"),
                "📋",
                _src("会议时间节点与议题安排表"),
            ),
            (
                "minutes",
                _src("会议纪要"),
                _src("其它文档"),
                "🗒️",
                _src("参会人员、决议与待办事项追踪"),
            ),
            (
                "todo",
                _src("待办清单"),
                _src("其它文档"),
                "☑️",
                _src("清单核对与跟进模板"),
            ),
            (
                "flyer",
                _src("活动传单"),
                _src("其它文档"),
                "📢",
                _src("高视觉冲击力的活动宣传单页"),
            ),
            (
                "recipe",
                _src("食谱卡片"),
                _src("其它文档"),
                "🍳",
                _src("配料表与制作步骤卡片"),
            ),
        ]
        from atboffice.modules.writer.templates import build_quire_template

        for tid, name, cat, icon, desc in quire_items:
            self.register(
                TemplateInfo(
                    id=tid,
                    name=name,
                    app="quire",
                    category=cat,
                    icon=icon,
                    description=desc,
                    builder=functools.partial(_build_ignoring_window, build_quire_template, tid),
                )
            )

        # 2. Ledger templates (8)
        ledger_items = [
            (
                "loan",
                _src("贷款分期偿还表"),
                _src("电子表格"),
                "🏦",
                _src("包含 PMT 计算与 60 期还款明细"),
            ),
            (
                "expense",
                _src("差旅报销单"),
                _src("电子表格"),
                "🧾",
                _src("差旅支出明细与自动统计汇总"),
            ),
            (
                "invoice",
                _src("销售发票"),
                _src("电子表格"),
                "💰",
                _src("含税率计算与客户账单凭证"),
            ),
            (
                "timecard",
                _src("考勤工时卡"),
                _src("电子表格"),
                "⏱️",
                _src("员工上下班打卡与加班核算"),
            ),
            (
                "budget",
                _src("个人月度预算"),
                _src("电子表格"),
                "📊",
                _src("月度收支预算与实际差异对比"),
            ),
            (
                "tasks",
                _src("项目任务追踪表"),
                _src("电子表格"),
                "📌",
                _src("任务责任人、截止日与状态跟踪"),
            ),
            (
                "shopping",
                _src("采购购物清单"),
                _src("电子表格"),
                "🛒",
                _src("品类预算与采购结算清单"),
            ),
            (
                "schedule",
                _src("周程安排表"),
                _src("电子表格"),
                "📅",
                _src("每周时间日程安排与备忘"),
            ),
        ]
        from atboffice.modules.spreadsheet.templates import build_ledger_template

        for tid, name, cat, icon, desc in ledger_items:
            self.register(
                TemplateInfo(
                    id=tid,
                    name=name,
                    app="ledger",
                    category=cat,
                    icon=icon,
                    description=desc,
                    builder=functools.partial(_build_ignoring_window, build_ledger_template, tid),
                )
            )

        # 3. Lectern templates (4)
        lectern_items = [
            (
                "status",
                _src("项目状态汇报"),
                _src("演示文稿"),
                "📈",
                _src("蓝图设计风格的进度汇报幻灯片"),
            ),
            (
                "meeting",
                _src("团队例会"),
                _src("演示文稿"),
                "👥",
                _src("草地设计风格的周会演示幻灯片"),
            ),
            (
                "lesson",
                _src("课程教案"),
                _src("演示文稿"),
                "🎓",
                _src("羊皮纸风格的课程讲义"),
            ),
            (
                "event",
                _src("活动通告"),
                _src("演示文稿"),
                "🎉",
                _src("暗夜风格的活动宣讲与通告"),
            ),
        ]
        from atboffice.modules.presentation.templates import build_lectern_template

        for tid, name, cat, icon, desc in lectern_items:
            self.register(
                TemplateInfo(
                    id=tid,
                    name=name,
                    app="lectern",
                    category=cat,
                    icon=icon,
                    description=desc,
                    builder=functools.partial(_build_ignoring_window, build_lectern_template, tid),
                )
            )
