"""配置工具包版本上报与页头更新提示（内存态，不保存 Cookie/会话）。

浏览器无法可靠读取本机已解压工具包版本；可靠信号是本地工具请求 worklist 时
通过 ``X-ReqMan-Toolkit-Version`` 上报。旧工具没有版本头时按“未知/旧版”处理。
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

from ..config import AUTO_UPDATE_PROTOCOL_VERSION

DATE_RE = re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,2})(?:\.(\d+))?")


@dataclass
class ToolkitReport:
    ip: str
    version: str
    latest: str
    package_id: str = ""
    category: str = ""
    ts: float = field(default_factory=time.time)


_lock = threading.Lock()
_reports: dict[str, ToolkitReport] = {}


def normalize_version(value: str | None) -> str:
    return str(value or "").strip()


def parse_date(value: str | None):
    match = DATE_RE.search(normalize_version(value))
    if not match:
        return None
    return tuple(int(part) for part in match.groups() if part is not None)


def is_outdated(installed: str | None, latest: str | None) -> tuple[bool, str]:
    """返回 (是否需要更新, 原因)。dev 为源码运行，不提示；未知/无法解析按旧版处理。"""
    current = normalize_version(installed)
    target = normalize_version(latest)
    if not target:
        return False, ""
    if current.lower() == "dev":
        return False, "dev"
    if not current or current in {"未知", "unknown"}:
        return True, "unknown"
    current_date = parse_date(current)
    latest_date = parse_date(target)
    if current_date is None:
        return True, "unknown"
    if latest_date is None:
        return False, ""
    return current_date < latest_date, "date"


def _message(installed: str, latest: str, reason: str) -> str:
    # 不回显客户端上报的 installed 原文，避免不可信版本头进入 HTML/日志消息。
    if reason == "unknown":
        return f"未检测到配置工具包版本，请重新下载最新配置工具包（v{latest}）。"
    return f"配置工具包有更新（最新 v{latest}），请重新下载配置工具包。"


def get_status(ip: str | None, latest: str | None) -> dict:
    key = ip or "?"
    with _lock:
        report = _reports.get(key)
        installed = report.version if report else ""
        reported = report is not None

    if not reported:
        # 浏览器无法主动读取本机工具包版本；没有本地工具 worklist 上报时不提示，
        # 避免所有未导出过的网页会话误报“工具包需更新”。
        return {
            "reported": False,
            "installed_version": None,
            "latest_version": normalize_version(latest) or None,
            "update_available": False,
            "supports_auto_update": False,
            "update_protocol_url": None,
            "download_url": "/toolkit/setup-package",
            "message": "",
        }

    outdated, reason = is_outdated(installed, latest)
    installed_tuple = parse_date(installed)
    auto_tuple = parse_date(AUTO_UPDATE_PROTOCOL_VERSION)
    supports_auto_update = bool(installed_tuple and auto_tuple and installed_tuple >= auto_tuple)
    message = _message(installed or "未知", normalize_version(latest), reason) if outdated else ""
    if outdated and not supports_auto_update:
        message += (
            " 当前旧版需手动下载覆盖一次：关闭导出窗口，解压覆盖原目录并运行 "
            "register_protocol.bat；完成后后续可一键更新。"
        )

    return {
        "reported": True,
        "installed_version": installed or None,
        "latest_version": normalize_version(latest) or None,
        "update_available": bool(outdated),
        "supports_auto_update": supports_auto_update,
        "update_protocol_url": "ReqManUpdate://reqman/update" if supports_auto_update else None,
        "download_url": "/toolkit/setup-package",
        "message": message,
    }


def record_report(ip: str | None, version: str | None, latest: str | None,
                  package_id: str = "", category: str = "") -> dict:
    key = ip or "?"
    normalized = normalize_version(version) or "未知"
    with _lock:
        _reports[key] = ToolkitReport(
            ip=key,
            version=normalized,
            latest=normalize_version(latest),
            package_id=package_id,
            category=category,
        )
    return get_status(key, latest)
