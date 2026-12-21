"""参考手册章节号：归一化、校验与搜索补全。

背景（2026-12 改造）：
    原先存 AirNavX 网页地址（URL），人工录入困难且易存错。
    改为存「文档类型 + 章节号 + 中文标题」，检索时按章节号在 AirNavX
    搜索页定位文档，按类型强校验首条结果。

    - AMM（维护手册任务）：TASK NN-NN-NN-NNN-NNN-X，末段可为 A / A01 / B …
    - IPC（图解零件目录）：FIG. NN-NN-NN-NN[A]

校验策略（2026-12 放宽）：
    四类统一只做**基本校验**（非空、长度、无控制字符、至少含字母或数字），
    不再校验具体格式。原先 AMM 要求末段单个字母，而真实编号存在
    `27-50-00-866-008-A01` 这类「字母+序号」后缀——过度校验把合法编号挡在门外，
    且实测该编号在 AirNavX 中可正常搜索与导出，说明问题只在校验层。

实测依据：
    - 搜索完整章节号时首条即目标文档（12 条样本命中 11，唯一例外是
      Excel 里 "FIG ." 含空格导致关键词不匹配，归一化后即可）。
    - 截断章节号（如只搜 32-42-27）会命中 AWM/TEM 等无关文档，
      因此应录入完整章节号（校验放宽后不再强制，由导出时首条匹配兜底）。
    - 带不带 TASK/FIG 前缀不改变搜索结果；前缀仍用于搜索关键词与自动识别。
"""
from __future__ import annotations

import re

# 文档类型
TYPE_AMM = "AMM"
TYPE_IPC = "IPC"
TYPE_PNR = "PNR"          # 件号：搜索后取首个非 PNR 结果（IPC-MF / IPC-IF 页面）
# 互换性：取 PNR 卡片本身，打印右侧「件号互换性」面板（Part/Vendor/Supplier 等）。
# 与 TYPE_PNR 用途不同：PNR 查「该件用在哪个图」，本类型查「该件号的互换性与厂商信息」。
TYPE_PNR_IPC = "PNR-IPC"
# 材料号：来自 AMM Consumable Materials 表 REFERENCE（如 CP1039），在 AMRO 件号库存管理查询截图
TYPE_MAT = "MAT"
MANUAL_TYPES = (TYPE_AMM, TYPE_IPC, TYPE_PNR, TYPE_PNR_IPC, TYPE_MAT)
# 搜索时使用的前缀（AirNavX 结果首条以 AMM / IPC-* 开头，用于强校验）；MAT 不走 AirNavX
SEARCH_PREFIX = {TYPE_AMM: "TASK", TYPE_IPC: "FIG.", TYPE_PNR: "", TYPE_PNR_IPC: "", TYPE_MAT: ""}
# 结果卡片应包含的类型标识；MAT 无 AirNavX 结果标识
RESULT_MARKER = {TYPE_AMM: "AMM", TYPE_IPC: "IPC-", TYPE_PNR: "", TYPE_PNR_IPC: "PNR", TYPE_MAT: ""}
# 输入框占位提示
TYPE_PLACEHOLDER = {
    TYPE_AMM: "例如 71-13-00-010-010-A",
    TYPE_IPC: "例如 24-21-51-81B",
    TYPE_PNR: "例如 NAS1149F0332P",
    TYPE_PNR_IPC: "例如 245512-5",
    TYPE_MAT: "例如 CP1039",
}
# 说明：不再有 HTML_PATTERN。
# 历史坑：曾按类型生成前端 pattern 属性，无 pattern 的类型会渲染成 pattern=""，
# 而浏览器把空 pattern 视为「只允许空串」——件号/互换性行因此永远校验失败、
# 整张表单无法提交（表现为"切到 AMM 再切回来才能保存"）。现已彻底移除该机制。
# 前端提示文案（仅基本校验，不做严格格式限制）
TYPE_HINT = {
    TYPE_AMM: "如 71-13-00-010-010-A 或 27-50-00-866-008-A01；仅做基本校验",
    TYPE_IPC: "如 24-21-51-81B；仅做基本校验",
    TYPE_PNR: "件号无格式要求，如 NAS1149F0332P；导出首个 IPC-MF/IF 页面",
    TYPE_PNR_IPC: "件号无格式要求，如 245512-5；导出该件号的互换性（PNR-IPC）页面",
    TYPE_MAT: "Consumable Materials 表 REFERENCE 列材料号，如 CP1039；在 AMRO 件号库存管理按 A320 查询并截图",
}

# 类型显示名（下拉选项与只读展示共用，避免「下拉写件号、详情写 PNR」的不一致）
TYPE_LABEL = {
    TYPE_AMM: "AMM",
    TYPE_IPC: "IPC",
    TYPE_PNR: "件号",
    TYPE_PNR_IPC: "互换性",
    TYPE_MAT: "材料号",
}

# 以下正则**仅用于 detect_type 的粘贴自动识别**，不参与校验。
# 末段允许字母+数字（如 A01），覆盖 AirNavX 真实编号形态。
_AMM_SHAPE = re.compile(r"^\d{2}-\d{2}-\d{2}-\d{3}-\d{3}-[A-Z0-9]+$")
_IPC_SHAPE = re.compile(r"^\d{2}-\d{2}-\d{2}-\d{2}[A-Z0-9]*$")

def normalize_chapter(raw: str, manual_type: str = "") -> str:
    """把用户输入归一化为可搜索的编号。

    章节号（AMM/IPC）会去掉 TASK/FIG 前缀与所有空白、转大写；
    件号（PNR）只去首尾空白——件号里的连字符、点、空格都有语义，
    且实测 AirNavX 搜索大小写无关，保留原样更友好。

    容错场景（实测来自真实 Excel）：
        "TASK 71-13-00-010-010-A"  -> "71-13-00-010-010-A"
        "FIG. 24-21-51-81B"        -> "24-21-51-81B"
        "FIG . 72-31-12-80"        -> "72-31-12-80"   ← 点号前有空格
        "  71-13-00-010-010-a "    -> "71-13-00-010-010-A"
        "  NAS1149F0332P  "        -> "NAS1149F0332P"（PNR）
    """
    text = str(raw or "").strip()
    if not text:
        return ""
    if manual_type in (TYPE_PNR, TYPE_PNR_IPC):
        return text
    text = text.upper()
    # 零宽字符常由网页/Excel 带入，肉眼不可见却会导致搜索与匹配失败
    text = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", text)
    # 全角/长横线统一成半角连字符（中文输入法常见）
    text = text.replace("\uff0d", "-").replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    # 去掉前缀（TASK / FIG / FIG. / FIG .）
    text = re.sub(r"^\s*(TASK|FIG)\s*\.?\s*", "", text)
    # 移除所有空白（应对 "FIG . 72-31-12-80"、"71 - 13 - 00" 等）
    text = re.sub(r"\s+", "", text)
    # 去掉可能残留的前后标点（含全角）
    text = text.strip(".,;:、，。；：")
    return text


# 基本校验的通用边界：只挡住明显无效的输入，不限定具体格式。
_MIN_LEN = 3
_MAX_LEN = 50


def validate_chapter(chapter: str, manual_type: str) -> tuple[bool, str]:
    """四类统一的基本校验。返回 (是否合法, 错误说明)。

    只校验：非空、长度在 3-50、无控制字符、至少含一个字母或数字。
    **不校验具体格式** —— 真实编号形态繁多（AMM 末段可为 A / A01 / B …，
    件号如 NAS1149F0332P / MS21042-3 / 856A2664G01-FZC），
    过度校验只会把合法编号挡在门外；是否对应正确文档由导出时
    「首条结果匹配」兜底。
    """
    if manual_type not in MANUAL_TYPES:
        return False, f"未知手册类型：{manual_type}"
    noun = "件号" if manual_type in (TYPE_PNR, TYPE_PNR_IPC) else "章节号"
    if not chapter:
        return False, f"{noun}不能为空"
    if len(chapter) < _MIN_LEN:
        return False, f"{noun}过短（至少 {_MIN_LEN} 个字符），当前为 {chapter}"
    if len(chapter) > _MAX_LEN:
        return False, f"{noun}过长（最多 {_MAX_LEN} 个字符），当前 {len(chapter)} 个字符"
    if any(ord(ch) < 32 for ch in chapter):
        return False, f"{noun}不能包含控制字符"
    if not any(ch.isalnum() for ch in chapter):
        return False, f"{noun}至少应包含一个字母或数字"
    return True, ""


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
    if _AMM_SHAPE.match(chapter):
        return TYPE_AMM
    if _IPC_SHAPE.match(chapter):
        return TYPE_IPC
    return ""


def search_keyword(chapter: str, manual_type: str) -> str:
    """构造搜索关键词：类型前缀 + 完整章节号。

    前缀不改变命中结果（实测），但让搜索意图明确，且便于日志排查。
    章节号必须完整——截断会命中 AWM/TEM 等无关文档。
    """
    prefix = SEARCH_PREFIX.get(manual_type, "")
    chapter = normalize_chapter(chapter, manual_type)
    return f"{prefix} {chapter}".strip() if prefix else chapter


def is_pw_engine(engine: str) -> bool:
    """是否为 PW（普惠）系列发动机；本机导出据此启用 IPC→PIPC 检索回退。

    兼容 PW1100、PW1100G-JM、带空格/连字符/下划线/斜杠及小写写法；
    V2500-A5、CFM56-5B、IAE 等返回 False。
    """
    text = re.sub(r"[\s\-_/]", "", str(engine or "").upper())
    return text.startswith("PW")


# PW 系列在 AirNavX 中的 IPC/PIPC 发动机图解零件目录口径（现场确认可固定）：
# 结果卡/目录名形如 `PIPC - Power Plant Illustrated Part Catalog - PW1127G-JM - PRATT WHITNEY`。
PIPC_ENGINE_CATALOG = "PW1127G-JM"
PIPC_MANUAL_TITLE = "PIPC - Power Plant Illustrated Part Catalog"
PIPC_PUBLISHER = "PRATT WHITNEY"


def ipc_card_kind(text: str) -> str:
    """识别 AirNavX 结果卡类型：PIPC / IPC-IF / IPC-MF / AMM / OTHER。"""
    upper = str(text or "").upper()
    if "PIPC" in upper:
        return "PIPC"
    if "IPC-IF" in upper:
        return "IPC_IF"
    if "IPC-MF" in upper:
        return "IPC_MF"
    if "AMM" in upper:
        return "AMM"
    return "OTHER"


def choose_ipc_card_index(cards: list[str], chapter: str, engine: str = "") -> int:
    """从搜索结果卡文本中选择 IPC/PIPC 目标卡，返回下标；无命中时回退 0。

    - 章节号归一化后必须出现在卡片文本中（与浏览器内联校验同口径）。
    - PW 发动机优先 PIPC（普惠发动机图解目录），其次 IPC-IF / PW ENGINE，最后通用 IPC-MF；
      非 PW 维持通用 IPC-MF / IPC-IF / PIPC 的顺序。
    - `PW1127G-JM` 是现场确认的 PIPC 固定发动机目录型号；适用性文本含 PW...G-JM 系列即可，
      不把单一型号写成所有 PW 飞机的硬过滤。
    """
    want = re.sub(r"\s+", "", str(chapter or "").upper())
    matched: list[int] = []
    for i, text in enumerate(cards or []):
        compact = re.sub(r"\s+", "", str(text or "").upper())
        if not want or want in compact:
            matched.append(i)
    if not matched:
        return 0

    def kind(i: int) -> str:
        return ipc_card_kind(cards[i])

    if is_pw_engine(engine):
        priority = ("PIPC", "IPC_IF", "IPC_MF")
    else:
        priority = ("IPC_MF", "IPC_IF", "PIPC")
    for pref in priority:
        for i in matched:
            if kind(i) == pref:
                return i
    return matched[0]


def result_matches(card_text: str, chapter: str, manual_type: str) -> bool:
    """校验搜索结果首条是否为期望文档（**语义参考实现**）。

    注意：实际导出路径 `tools/airnav_pdf/browser.py::search_document` 内联了
    同类校验（工具包独立分发、不 import 本模块），故本函数仅作为口径说明与
    单测载体，不被生产代码调用。修改校验规则时**两处必须同步**。

    实测：AMM 结果以 "AMM 32-42-27-000-001-A - ..." 开头，
         IPC 结果以 "IPC-MF FIG. 24-21-51-81B - ..." 开头，
         件号(PNR) 取 IPC-MF/IF，互换性(PNR-IPC) 取 PNR 卡片本身。
    因此要求「类型标识 + 完整章节号」同时出现，避免静默取错文档。
    """
    text = str(card_text or "").upper()
    if not text:
        return False
    if manual_type == TYPE_PNR:
        # 件号：结果必须是 IPC-MF / IPC-IF，而非 PNR 页
        if "PNR" in text:
            return False
        return "IPC-MF" in text or "IPC-IF" in text
    if manual_type == TYPE_PNR_IPC:
        # 互换性：必须是 PNR 卡片（右侧面板为该件号的互换性表格）
        return "PNR" in text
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
        chapter = normalize_chapter(raw_chapter, manual_type)
        # 整行都空 -> 跳过（允许留空行）
        if not manual_type and not chapter and not label.strip():
            continue
        if manual_type not in MANUAL_TYPES:
            return [], f"第 {index + 1} 条参考手册：请选择类型（AMM / IPC / 件号 / 互换性）", "manual_type"
        if not chapter:
            label_text = "件号" if manual_type in (TYPE_PNR, TYPE_PNR_IPC) else "章节号"
            return [], f"第 {index + 1} 条参考手册：请填写{label_text}", "manual_chapter"
        ok, message = validate_chapter(chapter, manual_type)
        if not ok:
            return [], f"第 {index + 1} 条参考手册：{message}", "manual_chapter"
        key = (manual_type, chapter)
        if key in seen:
            continue
        seen.add(key)
        out.append({"type": manual_type, "chapter": chapter, "label": label.strip()})
    return out, "", ""
