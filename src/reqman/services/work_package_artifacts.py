"""工作包替换时的包级外部产物清理。

只按本地工作包 ``package_id`` 归属可重新生成/下载的系统产物，例如逐包版本检查
报告和最近一次包版本检查状态。审计日志、备份、用户导出文件和全局共享基础数据
不属于可按 package_id 安全删除的包级产物。
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from ..config import OUTPUT_DIR

logger = logging.getLogger(__name__)

_REPORT_PACKAGE_ID_RE = re.compile(
    r"^amro_pkg_version_report_([0-9a-fA-F-]{36})\.xlsx$"
)
_PACKAGE_ID_IN_TEXT_RE = re.compile(r"([0-9a-fA-F-]{36})")


def _resolve_output_dir(output_dir: str | Path | None) -> Path:
    return Path(output_dir) if output_dir is not None else OUTPUT_DIR


def _status_file_belongs_to_ids(status_file: Path, package_ids: set[str]) -> bool:
    try:
        data = json.loads(status_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False
    haystack = json.dumps(data, ensure_ascii=False)
    return any(pid in haystack for pid in package_ids)


def artifact_paths_for_ids(package_ids: list[str] | set[str],
                           output_dir: str | Path | None = None) -> list[Path]:
    ids = {str(pid).strip() for pid in package_ids if str(pid or "").strip()}
    if not ids:
        return []

    directory = _resolve_output_dir(output_dir)
    paths: set[Path] = set()

    if directory.is_dir():
        for pid in ids:
            for path in directory.glob(f"*{pid}*"):
                if path.is_file():
                    paths.add(path)

        status_file = directory / "last_query_package_version.json"
        if status_file.is_file() and _status_file_belongs_to_ids(status_file, ids):
            paths.add(status_file)

    return sorted(paths)


def delete_work_package_artifacts(package_ids: list[str] | set[str],
                                  output_dir: str | Path | None = None) -> dict:
    ids = {str(pid).strip() for pid in package_ids if str(pid or "").strip()}
    paths = artifact_paths_for_ids(ids, output_dir=output_dir)
    deleted: list[str] = []
    errors: list[dict] = []

    for path in paths:
        try:
            path.unlink()
            deleted.append(str(path))
        except OSError as exc:
            logger.warning("删除旧工作包产物失败 %s: %s", path, exc)
            errors.append({"path": str(path), "error": str(exc)})

    # 内存中的最近包版本检查状态也属于旧包；运行中的任务不强制中断。
    try:
        from .amro_sync.query_runner import QUERY_STATUS

        status = QUERY_STATUS.get("package_version")
        if (
            status
            and status.get("package_id") in ids
            and status.get("status") != "running"
        ):
            QUERY_STATUS.pop("package_version", None)
    except Exception:
        logger.debug("清理旧工作包内存查询状态失败", exc_info=True)

    return {"deleted": deleted, "errors": errors}


def find_orphan_work_package_ids(store, output_dir: str | Path | None = None) -> set[str]:
    """找出产物文件仍在、但工作包数据库已不存在的 package_id。

    只识别系统生成且文件名/状态内容带 UUID 的包级产物，避免把用户导出文件误判为孤儿。
    """
    directory = _resolve_output_dir(output_dir)
    orphan_ids: set[str] = set()
    if not directory.is_dir():
        return orphan_ids

    for path in directory.glob("amro_pkg_version_report_*.xlsx"):
        match = _REPORT_PACKAGE_ID_RE.match(path.name)
        if not match:
            continue
        package_id = match.group(1)
        if not store.get_work_package(package_id):
            orphan_ids.add(package_id)

    status_file = directory / "last_query_package_version.json"
    if status_file.is_file():
        package_id = ""
        try:
            data = json.loads(status_file.read_text(encoding="utf-8"))
            package_id = str(
                data.get("package_id")
                or (data.get("data") or {}).get("package_id")
                or ""
            ).strip()
            if not package_id:
                match = _PACKAGE_ID_IN_TEXT_RE.search(json.dumps(data, ensure_ascii=False))
                package_id = match.group(1) if match else ""
        except (OSError, ValueError, TypeError):
            package_id = ""
        if package_id and not store.get_work_package(package_id):
            orphan_ids.add(package_id)

    return orphan_ids


def cleanup_orphan_work_package_artifacts(store, output_dir: str | Path | None = None) -> dict:
    """清理数据库中已删除工作包遗留的版本报告/包状态文件。"""
    orphan_ids = find_orphan_work_package_ids(store, output_dir=output_dir)
    if not orphan_ids:
        return {"package_ids": [], "deleted": [], "errors": []}

    result = delete_work_package_artifacts(orphan_ids, output_dir=output_dir)
    result["package_ids"] = sorted(orphan_ids)
    logger.info("清理孤儿工作包产物 package_ids=%s deleted=%s errors=%s",
                result["package_ids"], len(result.get("deleted", [])), len(result.get("errors", [])))
    return result


def delete_work_package_tree(store, package_id: str, *, reason: str = "manual",
                             output_dir: str | Path | None = None) -> dict | None:
    """删除单个工作包数据库记录，并同步清理其包级产物与查询状态。

    替换同身份整组旧包时走 store.replace_work_package_identity() 的原子写；
    普通删除、过期清理和未来手动删除统一走本函数，避免数据库记录与外部报告/状态孤儿化。
    """
    package_id = str(package_id or "").strip()
    if not package_id:
        return None

    wp = store.get_work_package(package_id)
    if not wp:
        return None

    db_deleted = store.delete_work_package(package_id)
    artifacts = delete_work_package_artifacts([package_id], output_dir=output_dir)
    summary = {
        "package_id": package_id,
        "reg": wp.get("reg", ""),
        "description": wp.get("description", ""),
        "date": wp.get("date", ""),
        "reason": reason,
        "db_deleted": bool(db_deleted),
        "artifacts": artifacts,
    }
    logger.info("工作包已删除 reason=%s package=%s reg=%s desc=%s date=%s artifacts_deleted=%s errors=%s",
                reason, package_id, summary["reg"], summary["description"], summary["date"],
                len(artifacts.get("deleted", [])), len(artifacts.get("errors", [])))
    return summary
