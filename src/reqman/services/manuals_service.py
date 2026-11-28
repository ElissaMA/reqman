"""参考手册聚合 — 按专业汇总工作包内工卡/工卡组的 AirNavX 手册地址。

数据来源：工作包 `matched`（含 category / set_id / set_name / task_code）。
工卡自身的 `manuals` 与其所属工卡组的 `manuals` 合并，URL 去重保序。
仅用于本地导出工具取清单，不做任何网络访问。
"""
from __future__ import annotations

from ..config import CATEGORIES
from .work_package_matcher import without_cancelled


def collect_all(store, package: dict) -> dict[str, list[dict]]:
    """一次遍历按专业分桶，返回 {专业: [{name, kind, urls}]}。

    单次读取工卡组索引 + 单次遍历 matched：5 个专业共享同一份扫描结果，
    避免每个专业都重读全库（预览页每次打开都会调用）。
    """
    matched = without_cancelled(package.get("matched"))
    sets_by_id = {s["id"]: s for s in store.get_all_sets()}

    # 先按 set_id 归组：组名 + 组手册 + 成员卡手册（一次遍历完成）
    set_manuals: dict[int, list] = {}
    set_names: dict[int, str] = {}
    card_items: list[dict] = []
    for item in matched:
        set_id = item.get("set_id")
        if set_id and set_id in sets_by_id:
            if set_id not in set_manuals:
                set_data = sets_by_id[set_id]
                set_names[set_id] = str(
                    set_data.get("name") or item.get("set_name") or f"工卡组{set_id}").strip()
                set_manuals[set_id] = list(set_data.get("manuals") or [])
            set_manuals[set_id] += list(item.get("manuals") or [])
        else:
            card_items.append(item)

    buckets: dict[str, list[dict]] = {category: [] for category in CATEGORIES}

    # 工卡组：以其**首个同专业成员**所属专业归类（组本身不带 category 过滤语义）
    set_category: dict[int, str] = {}
    for item in matched:
        set_id = item.get("set_id")
        if set_id and set_id in set_manuals and set_id not in set_category:
            set_category[set_id] = item.get("category", "")

    for set_id, urls in set_manuals.items():
        category = set_category.get(set_id, "")
        if category not in buckets:
            continue
        entries = _entries(urls)
        if entries:
            # 工卡组文件夹用组名
            buckets[category].append({
                "name": set_names.get(set_id, f"工卡组{set_id}"),
                "kind": "set",
                "manuals": entries,
            })

    # 独立工卡：按各自 category 归类，同号去重保留首条。
    # name 优先用中文 task_name（本地工具直接用它做文件夹名），无则回退工卡号。
    seen_codes: set[str] = set()
    for item in card_items:
        code = str(item.get("task_code", "")).strip()
        category = item.get("category", "")
        if not code or code in seen_codes or category not in buckets:
            continue
        seen_codes.add(code)
        entries = _entries(item.get("manuals") or [])
        if entries:
            buckets[category].append({
                "name": str(item.get("task_name") or code).strip(),
                "task_code": code,
                "kind": "card",
                "manuals": entries,
            })

    return buckets


def collect_manuals(store, package: dict, category: str) -> list[dict]:
    """收集某专业下的手册清单，返回 [{name, kind, urls}]。"""
    return collect_all(store, package).get(category, [])


def _entries(manuals: list) -> list[dict]:
    """URL 去重保序，保留 label 供本地工具用作 PDF 文件名。"""
    out: list[dict] = []
    seen: set[str] = set()
    for manual in manuals:
        if not isinstance(manual, dict):
            continue
        url = str(manual.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "label": str(manual.get("label") or "").strip()})
    return out


def _dedupe(manuals: list) -> list[str]:
    """URL 去重保序，过滤空值与非字符串。"""
    out: list[str] = []
    for manual in manuals:
        url = manual.get("url") if isinstance(manual, dict) else None
        if isinstance(url, str) and url.strip() and url.strip() not in out:
            out.append(url.strip())
    return out


def summary(store, package: dict) -> dict:
    """按专业统计手册数，供预览页下拉。单次遍历。"""
    return {category: sum(len(g["manuals"]) for g in groups)
            for category, groups in collect_all(store, package).items()}
