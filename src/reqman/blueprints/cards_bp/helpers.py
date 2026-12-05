"""工卡蓝图共享解析/校验辅助函数。"""

import logging
from datetime import datetime

from flask import current_app, flash, redirect, render_template, request

from ...config import CATEGORIES, REMINDER_TYPES, TASK_TYPES, USAGE_TYPES
from ...services.card_service import ServiceError
from ...utils.error_handlers import ValidationError, is_ajax, safe_referrer
from ...utils.response import api_error

logger = logging.getLogger(__name__)


def _collect_submitted_manuals(form) -> list[dict]:
    """从已提交表单原样收集手册行，供校验失败时回填。

    与 _parse_manuals 的区别：**不做校验**，非法值也原样带回，
    否则用户重渲染后已填内容会丢失。
    """
    types = form.getlist("manual_type[]")
    chapters = form.getlist("manual_chapter[]")
    labels = form.getlist("manual_label[]")
    out: list[dict] = []
    for index in range(max(len(types), len(chapters))):
        manual_type = (types[index] if index < len(types) else "") or ""
        chapter = (chapters[index] if index < len(chapters) else "") or ""
        label = (labels[index] if index < len(labels) else "") or ""
        if not (manual_type.strip() or chapter.strip() or label.strip()):
            continue
        out.append({
            "type": manual_type.strip().upper(),
            "chapter": chapter.strip(),
            "label": label.strip(),
        })
    return out


def _parse_manuals():
    """解析参考手册列表，返回 (manuals, error_msg, error_field)。

    表单字段：manual_type[] / manual_chapter[] / manual_label[] 按序配对。
    存储结构：{"type": "AMM"|"IPC", "chapter": "71-13-00-010-010-A", "label": "..."}

    2026-12 改造：由「存 AirNavX 网页地址」改为「存类型 + 章节号」。
    章节号便于人工录入与核对，检索时按章节号在 AirNavX 搜索定位文档。
    校验包含归一化（剥 TASK/FIG 前缀、去空格、转大写）与格式检查。
    """
    from ...services.manual_chapter import parse_typed_manuals

    types = request.form.getlist("manual_type[]")
    chapters = request.form.getlist("manual_chapter[]")
    labels = request.form.getlist("manual_label[]")
    manuals, error_msg, error_field = parse_typed_manuals(types, chapters, labels)
    if error_msg:
        return None, error_msg, error_field
    return manuals, None, None


def _parse_and_validate_tools_mats():
    """解析并验证工具/航材。

    返回 (tools, materials, tools_confirmed, materials_confirmed, error_msg)。
    error_msg 为**错误文案**而非响应对象：由路由决定「AJAX 返回 JSON」
    还是「非 AJAX 重渲染表单」——后者才能回填用户已填内容（否则 302 重定向
    会让整张长表单内容全部丢失，回填函数也就形同空转）。
    """
    tools, materials = current_app.extensions['card_service'].parse_tools_mats(request.form)
    tools_confirmed = bool(tools) or (not tools and bool(request.form.get("confirm_no_tools")))
    materials_confirmed = bool(materials) or (not materials and bool(request.form.get("confirm_no_mats")))

    if not tools and not tools_confirmed:
        return None, None, None, None, "请添加工具或确认无工具", "tool_name"
    if not materials and not materials_confirmed:
        return None, None, None, None, "请添加航材或确认无航材", "mat_name"

    return tools, materials, tools_confirmed, materials_confirmed, None, None


def _parse_reminder():
    """解析提醒字段并校验：提醒类型非空 或 确认无需提醒。

    返回 (reminder_type, reminder_confirmed, error_msg, error_field)。
    """
    reminder_type = request.form.get("reminder_type", "").strip()
    reminder_confirmed = bool(reminder_type) or (not reminder_type and bool(request.form.get("confirm_no_reminder")))
    if not reminder_type and not reminder_confirmed:
        return None, None, "请选择提醒类型或确认无需提醒", "reminder_type"
    return reminder_type, reminder_confirmed, None, None


def _form_error(message, field, template, redirect_target, render_kwargs):
    """校验失败的统一处理：AJAX 回 JSON，非 AJAX 重渲染表单并回填。

    非 AJAX 必须重渲染而非 302——否则用户在长表单里填的工具/航材/手册
    会全部丢失（这正是 *_form_render_kwargs 存在的目的）。
    """
    if is_ajax():
        return api_error(message, status_code=200, field=field)
    flash(message, "error")
    if template:
        return render_template(template, **render_kwargs)
    return redirect(safe_referrer(redirect_target))


def _parse_write_date() -> str:
    """编写日期（date 输入 → YYYY-MM-DD；留空返回空串）。"""
    v = (request.form.get("write_date") or "").strip()
    if not v:
        return ""
    try:
        return datetime.fromisoformat(v).date().isoformat()
    except ValueError as e:
        raise ValidationError("编写日期格式不正确，应为 YYYY-MM-DD", "write_date") from e


def _card_form_render_kwargs(form, card=None, edit_mode=False):
    """校验失败 re-render 时回填已填值，避免整张表单重填（A3）。

    - 新增：以提交值构造 card 字典，模板按 card.* 渲染。
    - 编辑：以原记录为底，覆盖用户已改字段。
    - 工具/航材：尽力从提交解析；半空行解析失败时降级为空（用户需重填该行）。
    """
    submitted = {
        "task_code": form.get("task_code", ""),
        "task_name": form.get("task_name", ""),
        "category": form.get("category", ""),
        "task_type": form.get("task_type", ""),
        "write_date": (form.get("write_date", "") or "")[:10],
        "reminder_type": form.get("reminder_type", ""),
        "reminder_confirmed": bool(form.get("reminder_type")) or bool(form.get("confirm_no_reminder")),
        "tools_confirmed": bool(form.get("confirm_no_tools")),
        "materials_confirmed": bool(form.get("confirm_no_mats")),
        "remark": form.get("remark", ""),
        "card_ok": bool(card and card.get("card_ok")) if card else False,
    }
    if edit_mode and card:
        merged = dict(card)
        merged.update(submitted)
        card_for_render = merged
    else:
        card_for_render = submitted

    tools, materials = [], []
    try:
        tools, materials = current_app.extensions['card_service'].parse_tools_mats(form)
    except ServiceError:
        tools, materials = [], []

    # 校验失败重渲染时回填参考手册（原样带回，非法值也保留供用户修正）
    manuals_for_render = _collect_submitted_manuals(form)

    return {
        "card": card_for_render,
        "tools": tools,
        "materials": materials,
        "manuals": manuals_for_render,
        "categories": CATEGORIES,
        "task_types": TASK_TYPES,
        "usage_types": USAGE_TYPES,
        "edit_mode": edit_mode,
        "prefill_code": "",
        "prefill_name": "",
        "prefill_category": "",
        "prefill_task_type": "",
        "reminder_types": REMINDER_TYPES,
    }


def _set_form_render_kwargs(form, set=None, edit_mode=False):
    """工卡组校验失败 re-render 回填（A3），结构与 _card_form_render_kwargs 一致。"""
    submitted = {
        "name": form.get("name", ""),
        "description": form.get("description", ""),
        "category": form.get("category", ""),
        "reminder_type": form.get("reminder_type", ""),
        "reminder_confirmed": bool(form.get("reminder_type")) or bool(form.get("confirm_no_reminder")),
        "tools_confirmed": bool(form.get("confirm_no_tools")),
        "materials_confirmed": bool(form.get("confirm_no_mats")),
        "card_ok": bool(set and set.get("card_ok")) if set else False,
    }
    if edit_mode and set:
        merged = dict(set)
        merged.update(submitted)
        set_for_render = merged
    else:
        set_for_render = submitted

    codes = form.getlist("card_codes[]")
    all_cards = current_app.extensions['card_service'].list_cards()
    code_map = {c["task_code"]: c.get("task_name", "") for c in all_cards}
    set_card_codes = [{"code": c, "name": code_map.get(c, "")} for c in codes]

    # 校验失败重渲染时回填三块动态表格。
    # 模板已统一为「路由传参」（tables.tool_table(tools) 等），故三者都要回填，
    # 否则失败重渲染后用户已填的工具/航材/手册会全部丢失。
    tools, materials = [], []
    try:
        tools, materials = current_app.extensions['card_service'].parse_tools_mats(form)
    except ServiceError:
        tools, materials = [], []

    manuals_for_render = _collect_submitted_manuals(form)

    return {
        "set": set_for_render,
        "set_card_codes": set_card_codes,
        "tools": tools,
        "materials": materials,
        "manuals": manuals_for_render,
        "categories": CATEGORIES,
        "usage_types": USAGE_TYPES,
        "reminder_types": REMINDER_TYPES,
    }


def _aircraft_form_render_kwargs(form, ac=None, edit_mode=False):
    """飞机信息校验失败 re-render 回填（A3）。"""
    submitted = {
        "reg": form.get("reg", ""),
        "model": form.get("model", ""),
        "engine": form.get("engine", ""),
        "fsn": form.get("fsn", ""),
        "msn": form.get("msn", ""),
        "apu": form.get("apu", ""),
    }
    if edit_mode and ac:
        merged = dict(ac)
        merged.update(submitted)
        ac_for_render = merged
    else:
        ac_for_render = submitted
    return {"ac": ac_for_render, "edit_mode": edit_mode}
