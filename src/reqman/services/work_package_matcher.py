"""工作包工卡匹配服务 — 从 packages_bp 提取，供 generate_bp 复用"""

import copy
import logging
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from ..config import GX_FIXED_CODES, GX_PREFIX

logger = logging.getLogger(__name__)


def is_cancelled_item(item: dict) -> bool:
    """统一判断工作清单项是否撤销（AMRO/Excel 两入口共用）。

    Excel 依备注识别。AMRO 详情用 CONDITION 状态域，**仅临时变更的行才带该字段**：
    正常工作包绝大多数行没有 CONDITION（实测 2026-11：328K 包 126 张卡仅 1 张有、
    304J 包 146 张卡仅 2 张有），缺字段是常态而非异常。
    已实测取值：``N``=新增（正常）、``D``=撤销。``CX`` 为防御性兼容（尚未在真实数据中观测到）。
    不读取 item 的 cancelled 布尔值，避免把主库作废语义混入清单撤销判定。
    """
    remark = unicodedata.normalize("NFKC", str(item.get("remark") or ""))
    remark = re.sub(r"\s+", "", remark)
    if "撤销" in remark:
        return True
    condition = str(item.get("condition") or item.get("CONDITION") or "").strip().upper()
    return condition in {"D", "CX"}


def without_cancelled(items) -> list:
    """剔除清单撤销项：撤销工卡不进入需求单/提醒单/工具清单/参考手册等任何输出。

    全系统唯一的撤销过滤入口——各处不要各自写 `if not is_cancelled_item(...)`，
    否则撤销规则变化时容易只改一处。
    """
    return [item for item in (items or []) if not is_cancelled_item(item)]


def match_work_package_items(all_items, store, service, aircraft_info=None):
    """对原始工作清单项执行数据库匹配，返回 (matched, new_cards, cancelled)

    匹配规则：
    - 数据库有工卡且工具/航材/提醒三块均已确认 → matched
    - 数据库有工卡但任一确认缺失（工具/航材/提醒） → new_cards（需人工补全）
    - 数据库无工卡 → new_cards
    - 工卡号命中数据库中已作废的卡 → cancelled（库级作废，区别于清单撤销标记）；
      不落入 new_cards——否则提示"去新增"又因工卡号被作废卡占用而新增失败，自相矛盾
    """
    matched = []
    new_cards = []
    cancelled = []

    # 单次读取批量查卡，避免逐卡 N+1 整库重读
    codes = [str(item.get("task_code", "")).strip() for item in all_items]
    cards_by_code = store.find_by_codes(codes)
    # 未命中的号若对应数据库已作废卡 → 归入 cancelled（仅在存在未命中时才多读一次）
    missing_codes = {c for c in dict.fromkeys(codes) if c and c not in cards_by_code}
    cancelled_by_code = (
        {c.get("task_code", ""): c for c in store.get_all(include_cancelled=True)
         if c.get("cancelled")} if missing_codes else {})

    for item in all_items:
        item["cancelled"] = is_cancelled_item(item)
        if item["cancelled"]:
            item["status"] = "cancelled"
            cancelled.append(item)
            continue

        code = str(item.get("task_code", "")).strip()
        card = cards_by_code.get(code)
        if card:
            item["reminder_type"] = card.get("reminder_type", "")
            item["card_ok"] = card.get("card_ok", False)
            item["reminder_confirmed"] = card.get("reminder_confirmed", False)
            # 三块（工具/航材/提醒）任一未确认 → 需人工补全
            tools = card.get("tools", [])
            materials = card.get("materials", [])
            # 参考手册与工具/航材同源：匹配时一并快照，否则下游(参考手册导出)
            # 从 matched 取数永远为空（2026-11 缺陷：ACM 卡填了地址却导不出）
            manuals = card.get("manuals", [])
            tools_confirmed = card.get("tools_confirmed", False)
            materials_confirmed = card.get("materials_confirmed", False)
            reminder_confirmed = item["reminder_confirmed"]
            is_unconfigured = not (tools_confirmed and materials_confirmed and reminder_confirmed)

            if is_unconfigured:
                item["status"] = "new"
                item["db_id"] = card["id"]
                item["task_name"] = card.get("task_name", "")
                item["category"] = card.get("category", "")
                item["task_type"] = card.get("task_type", "")
                item["manuals"] = copy.deepcopy(manuals)
                item["unconfirmed"] = True
                new_cards.append(item)
            else:
                item["status"] = "matched"
                item["db_id"] = card["id"]
                item["set_id"] = card.get("set_id")
                item["category"] = card.get("category", item.get("category"))
                item["task_type"] = card.get("task_type", item.get("task_type"))
                item["tools"] = tools
                item["materials"] = materials
                item["manuals"] = copy.deepcopy(manuals)
                matched.append(item)
        elif code and code in cancelled_by_code:
            # 数据库级作废：不参与匹配与输出，也不提示新增（作废页可恢复）
            item["status"] = "cancelled"
            item["cancelled"] = True
            item["db_cancelled"] = True
            cancelled.append(item)
        else:
            item["status"] = "new"
            new_cards.append(item)

    service.propagate_set_data(matched, all_items, new_cards,
                               cards_by_code=cards_by_code, cancelled=cancelled)
    service.dedup_by_set(matched, new_cards,
                         cards_by_code=cards_by_code, cancelled=cancelled)

    # 开工和收尾构型（GX）：在组逻辑之后追加，既不占用 set_id 名额，
    # 也不会被工卡组的去重/传播影响。
    matched.extend(_pick_gx_items(store, aircraft_info or {}))
    return matched, new_cards, cancelled


def _pick_gx_items(store, aircraft_info: dict) -> list[dict]:
    """挑出本工作包应带的开工和收尾构型（GX）卡，转成 matched 形态。

    约定（与 config.GX_PREFIX / GX_FIXED_CODES 一致）：
    - 发动机：GX-{aircraft_info.engine}，如 V2500-A5 → GX-V2500-A5、PW1100 → GX-PW1100
    - 机体 / 电子 / 特检：固定卡 GX-JT / GX-DZ / GX-TJ，不按机型细分，缺卡自动跳过

    GX 是自编构型数据源，**不参与工卡检查与作废判定**：
    不套用 card_ok / reminder_confirmed，直接置 status="matched"，
    并打 is_gx=True 供预览统计排除（不计入工卡数）。
    缺卡或未录入时返回空/跳过，不影响原有导出。
    """
    engine = str((aircraft_info or {}).get("engine") or "").strip()
    wanted = {code.upper() for code in GX_FIXED_CODES}
    if engine:
        wanted.add(f"{GX_PREFIX}{engine}".upper())

    # 用编码索引精确取（V3.8.1）：wanted 最多 3 个确定工卡号，
    # 原实现遍历全库 714 张卡只为找这 3 张，浪费一次整库读盘。
    # 用编码索引精确取（V3.8.1）：wanted 最多 3 个确定工卡号，
    # 原实现遍历全库 714 张卡只为找这 3 张，浪费一次整库读盘。
    # 按 wanted 的原始顺序输出，保证 matched 顺序稳定（不随 dict 顺序漂移）。
    by_code = store.find_by_codes(sorted(wanted))
    return [_gx_to_matched(by_code[code]) for code in sorted(wanted) if code in by_code]


def _gx_to_matched(card: dict) -> dict:
    """把 GX 卡转成 matched 项：跳过检查语义，但保留手册/工具/航材。"""
    return {
        "task_code": str(card.get("task_code") or "").strip(),
        "task_name": str(card.get("task_name") or "").strip(),
        "category": card.get("category", ""),
        "task_type": card.get("task_type", ""),
        "remark": card.get("remark", ""),
        "condition": "",
        "source": "开工构型",
        "cancelled": False,
        "reminder_type": "",
        "card_ok": True,
        "reminder_confirmed": True,
        "status": "matched",
        "is_gx": True,                    # 预览统计据此排除（不计入工卡数）
        "db_id": card.get("id"),
        "set_id": None,
        "tools": list(card.get("tools") or []),
        "materials": list(card.get("materials") or []),
        "manuals": list(card.get("manuals") or []),
    }


def apply_match(pkg_data: dict, store, service) -> dict:
    """执行匹配并写回派生字段 —— 预览自动刷新与手动重匹配共用的计算入口。

    导入只存原始清单行；此处集中完成匹配、未确认工卡归入新工卡区，
    以及 cancelled_count / routine_count / other_count / is_matched / generated_at 统计。
    """
    all_items = pkg_data.get("all_items", [])
    aircraft_info = pkg_data.get("aircraft_info", {})
    matched, new_cards, cancelled = match_work_package_items(
        all_items, store, service, aircraft_info)

    # 三块（工具/航材/提醒）任一未确认的工卡从已匹配移入新工卡区域。
    # 一次性批量查卡，避免循环内逐条 find_by_code 的 N+1 整库重读。
    codes = [item["task_code"] for item in matched if item.get("task_code")]
    cards_by_code = store.find_by_codes(codes)
    unconfirmed = []
    still_matched = []
    for item in matched:
        # GX 开工构型不参与工具/航材/提醒的完备性检查，原样保留在已匹配区
        if item.get("is_gx"):
            still_matched.append(item)
            continue
        card = cards_by_code.get(item.get("task_code", ""))
        if card:
            tools_ok = card.get("tools_confirmed", False)
            materials_ok = card.get("materials_confirmed", False)
            reminder_ok = card.get("reminder_confirmed", False)
            if not (tools_ok and materials_ok and reminder_ok):
                item["status"] = "new"
                item["unconfirmed"] = True
                item["reason"] = "工具/航材/提醒未完善"
                unconfirmed.append(item)
            else:
                still_matched.append(item)
        else:
            still_matched.append(item)
    matched[:] = still_matched

    pkg_data["matched"] = matched
    pkg_data["new_cards"] = unconfirmed + new_cards
    pkg_data["cancelled"] = cancelled
    pkg_data["cancelled_count"] = sum(1 for item in cancelled if is_cancelled_item(item))
    pkg_data["routine_count"] = sum(1 for i in all_items if i.get("source") == "例行")
    pkg_data["other_count"] = sum(1 for i in all_items if i.get("source") == "其他")
    pkg_data["is_matched"] = True
    pkg_data["generated_at"] = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")
    return pkg_data


def rematch_and_save(pkg_data: dict, store, service) -> dict:
    """按当前本地数据重新匹配并持久化工作包；打开预览时调用。"""
    apply_match(pkg_data, store, service)
    store.save_work_package(pkg_data)
    return pkg_data
