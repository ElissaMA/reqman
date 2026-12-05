"""参考手册章节号：归一化、校验与搜索补全。

背景（2026-12 改造）：
    原先存 AirNavX 网页地址（URL），人工录入困难且易存错。
    改为存「文档类型 + 章节号 + 中文标题」，检索时按章节号在 AirNavX
    搜索页定位文档，按类型强校验首条结果。

    - AMM（维护手册任务）：TASK NN-NN-NN-NNN-NNN-X
    - IPC（图解零件目录）：FIG. NN-NN-NN-NN[A]

实测依据：
    - 搜索完整章节号时首条即目标文档（12 条样本命中 11，唯一例外是
      Excel 里 "FIG ." 含空格导致关键词不匹配，归一化后即可）。
    - 截断章节号（如只搜 32-42-27）会命中 AWM/TEM 等无关文档，
      因此必须用完整章节号。
    - 带不带 TASK/FIG 前缀不改变搜索结果，但前缀决定校验标准。
"""
from __future__ import annotations

import re

# 文档类型
TYPE_AMM = "AMM"
TYPE_IPC = "IPC"
MANUAL_TYPES = (TYPE_AMM, TYPE_IPC)
TYPE_LABELS = {TYPE_AMM: "AMM（TASK 任务）", TYPE_IPC: "IPC（FIG 图号）"}
# 搜索时使用的前缀（AirNavX 结果首条以 AMM / IPC-* 开头，用于强校验）
SEARCH_PREFIX = {TYPE_AMM: "TASK", TYPE_IPC: "FIG."}
# 结果卡片应包含的类型标识
RESULT_MARKER = {TYPE_AMM: "AMM", TYPE_IPC: "IPC-"}
# 输入框占位提示
TYPE_PLACEHOLDER = {
    TYPE_AMM: "例如 71-13-00-010-010-A",
    TYPE_IPC: "例如 24-21-51-81B",
}
# HTML pattern 属性用的正则（去掉 Python 的锚点写法，浏览器自带整串匹配）
# 与 _AMM_RE / _IPC_RE 必须同步，否则前端放行而后端拒绝。
HTML_PATTERN = {
    TYPE_AMM: r"\d{2}-\d{2}-\d{2}-\d{3}-\d{3}-[A-Za-z]",
    TYPE_IPC: r"\d{2}-\d{2}-\d{2}-\d{2}[A-Za-z]?",
}
# 前端提示文案
TYPE_HINT = {
    TYPE_AMM: "格式：NN-NN-NN-NNN-NNN-X，如 71-13-00-010-010-A",
    TYPE_IPC: "格式：NN-NN-NN-NN[A]，如 24-21-51-81B",
}

# AMM：NN-NN-NN-NNN-NNN-X
_AMM_RE = re.compile(r"^\d{2}-\d{2}-\d{2}-\d{3}-\d{3}-[A-Z]$")
# IPC：NN-NN-NN-NN[A]（末段字母可选）
_IPC_RE = re.compile(r"^\d{2}-\d{2}-\d{2}-\d{2}[A-Z]?$")

def normalize_chapter(raw: str) -> str:
    """把用户输入归一化为纯章节号（不含 TASK/FIG 前缀）。

    容错场景（实测来自真实 Excel）：
        "TASK 71-13-00-010-010-A"  -> "71-13-00-010-010-A"
        "FIG. 24-21-51-81B"        -> "24-21-51-81B"
        "FIG . 72-31-12-80"        -> "72-31-12-80"   ← 点号前有空格
        "  71-13-00-010-010-a "    -> "71-13-00-010-010-A"
    """
    text = str(raw or "").strip().upper()
    if not text:
        return ""
    # 去掉前缀（TASK / FIG / FIG. / FIG .）
    text = re.sub(r"^\s*(TASK|FIG)\s*\.?\s*", "", text)
    # 移除所有空白（应对 "FIG . 72-31-12-80"、"71 - 13 - 00" 等）
    text = re.sub(r"\s+", "", text)
    # 去掉可能残留的前后标点
    text = text.strip(".,;:、，。；：")
    return text


def validate_chapter(chapter: str, manual_type: str) -> tuple[bool, str]:
    """校验章节号是否符合该类型的格式。返回 (是否合法, 错误说明)。"""
    if manual_type not in MANUAL_TYPES:
        return False, f"未知手册类型：{manual_type}"
    if not chapter:
        return False, "章节号不能为空"
    if manual_type == TYPE_AMM:
        if _AMM_RE.match(chapter):
            return True, ""
        return False, (
            f"AMM 章节号格式应为 NN-NN-NN-NNN-NNN-X（如 71-13-00-010-010-A），"
            f"当前为 {chapter}"
        )
    if _IPC_RE.match(chapter):
        return True, ""
    return False, (
        f"IPC 图号格式应为 NN-NN-NN-NN 或 NN-NN-NN-NN+A（如 24-21-51-81B），"
        f"当前为 {chapter}"
    )


def detect_type(raw: str) -> str:
    """从用户粘贴内容猜测类型；无法判定时返回空串。

    用于「粘贴自动识别」：带 TASK 前缀 -> AMM，带 FIG 前缀 -> IPC，
    否则按号码形态推断（5 段+字母 -> AMM，4 段 -> IPC）。
    """
    text = str(raw or "").strip().upper()
    if not text:
        return ""
    if re.match(r"^\s*TASK\b", text):
        return TYPE_AMM
    if re.match(r"^\s*FIG\b", text):
        return TYPE_IPC
    chapter = normalize_chapter(text)
    if _AMM_RE.match(chapter):
        return TYPE_AMM
    if _IPC_RE.match(chapter):
        return TYPE_IPC
    return ""


def search_keyword(chapter: str, manual_type: str) -> str:
    """构造搜索关键词：类型前缀 + 完整章节号。

    前缀不改变命中结果（实测），但让搜索意图明确，且便于日志排查。
    章节号必须完整——截断会命中 AWM/TEM 等无关文档。
    """
    prefix = SEARCH_PREFIX.get(manual_type, "")
    chapter = normalize_chapter(chapter)
    return f"{prefix} {chapter}".strip() if prefix else chapter


def result_matches(card_text: str, chapter: str, manual_type: str) -> bool:
    """校验搜索结果首条是否为期望文档。

    实测：AMM 结果以 "AMM 32-42-27-000-001-A - ..." 开头，
         IPC 结果以 "IPC-MF FIG. 24-21-51-81B - ..." 开头。
    因此要求「类型标识 + 完整章节号」同时出现，避免静默取错文档。
    """
    text = str(card_text or "").upper()
    if not text:
        return False
    marker = RESULT_MARKER.get(manual_type, "")
    if marker and marker not in text:
        return False
    return normalize_chapter(chapter) in normalize_chapter(text)


def parse_typed_manuals(types: list, chapters: list, labels: list) -> tuple[list, str, str]:
    """解析表单提交的手册行，返回 (manuals, error_msg, error_field)。

    表单字段：manual_type[] / manual_chapter[] / manual_label[] 按序配对。
    校验：类型合法、章节号非空且符合格式、同类型下章节号去重。
    """
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    count = max(len(types), len(chapters))
    for index in range(count):
        raw_type = (types[index] if index < len(types) else "") or ""
        raw_chapter = (chapters[index] if index < len(chapters) else "") or ""
        label = (labels[index] if index < len(labels) else "") or ""

        manual_type = raw_type.strip().upper()
        chapter = normalize_chapter(raw_chapter)
        # 整行都空 -> 跳过（允许留空行）
        if not manual_type and not chapter and not label.strip():
            continue
        if manual_type not in MANUAL_TYPES:
            return [], f"第 {index + 1} 条参考手册：请选择类型（AMM 或 IPC）", "manual_type"
        if not chapter:
            return [], f"第 {index + 1} 条参考手册：请填写章节号", "manual_chapter"
        ok, message = validate_chapter(chapter, manual_type)
        if not ok:
            return [], f"第 {index + 1} 条参考手册：{message}", "manual_chapter"
        key = (manual_type, chapter)
        if key in seen:
            continue
        seen.add(key)
        out.append({"type": manual_type, "chapter": chapter, "label": label.strip()})
    return out, "", ""
