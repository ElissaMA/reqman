"""AirNavX 手册 URL 处理：清洗飞机适用性参数，构造打印地址。

背景（实测）：参考手册地址是从浏览器地址栏复制的，`wc` 里常残留上次查询的
`tailNumber`/`FSN`。若不剥离，页面会按旧飞机渲染，且下拉选择后页眉读不到机号
（实测返回 None），导致 PDF 页脚无机号、无法自证适用性。
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# 需要在 wc 内剥离的飞机相关键（小写比较）
AIRCRAFT_KEYS = frozenset({"tailnumber", "msn", "fsn", "tn", "tail_number"})


def clean_url(url: str) -> str:
    """剥离 URL 中的飞机适用性参数，保留 actype/customization/doctype/itemId/itemType。

    支持三种遗留写法：wc 内分段（`tailNumber:N6540`）、独立 query 参数、以及
    AirNavX 自动补全的 `FSN:xxx`。
    """
    parts = urlsplit(url.strip())
    query = dict(parse_qsl(parts.query, keep_blank_values=True))

    for key in list(query):
        if key.lower() in AIRCRAFT_KEYS:
            query.pop(key, None)

    wc = query.get("wc")
    if wc:
        kept = [
            seg for seg in wc.split(";")
            if seg.strip() and seg.split(":", 1)[0].strip().lower() not in AIRCRAFT_KEYS
        ]
        query["wc"] = ";".join(kept)

    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, safe=";:/"), ""))


def is_airnav_url(url: str) -> bool:
    """是否为 AirNavX 文档地址（防止误填外链）。"""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and "/airnavx/" in parts.path
