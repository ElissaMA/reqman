"""工作包蓝图 — 上传工作清单 + 工卡匹配 + AMRO 直读拉包"""

import asyncio
import json
import logging
import os
import tempfile
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
from flask import Blueprint, current_app, flash, redirect, render_template, request

from ..config import CATEGORIES, OUTPUT_DIR
from ..models.json_store import WorkPackageLimitError, WorkPackageReplaceConfirmationRequired
from ..services import amro_sync
from ..services.connectors import amro
from ..services.connectors.amro import AmroSessionExpired
from ..services.work_package_artifacts import delete_work_package_artifacts, delete_work_package_tree
from ..services.work_package_matcher import apply_match, is_cancelled_item
from ..services.worklist_parser import WorklistError, merge_aircraft_info, parse_worklist
from ..utils.dates import fmt_date10
from ..utils.error_handlers import NotFoundError, ValidationError, is_ajax
from ..utils.messages import MESSAGES
from ..utils.response import api_error, api_success
from ..utils.validators import validate_file_extension

logger = logging.getLogger(__name__)

packages_bp = Blueprint("packages", __name__)


# ======================== 辅助函数 ========================



def _parse_wp_date(date_str):
    """解析 'YYYY.MM.DD' / 'YYYY-MM-DD' 格式日期，失败返回 None"""
    try:
        parts = str(date_str or "").strip().replace("-", ".").split(".")
        if len(parts) != 3:
            return None
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, TypeError):
        return None


def _work_package_summary(wp: dict) -> dict:
    info = wp.get("aircraft_info") or {}
    return {
        "package_id": wp.get("package_id"),
        "date": wp.get("date") or info.get("date") or "",
        "generated_at": wp.get("generated_at"),
        "source": wp.get("source") or ("AMRO" if info.get("package") else "UPLOAD"),
        "revnr": info.get("package") or "",
    }


def _replace_confirmation_response(exc: WorkPackageReplaceConfirmationRequired):
    existing = [_work_package_summary(wp) for wp in exc.matches]
    existing.sort(key=lambda item: _parse_wp_date(item.get("date")) or date.min, reverse=True)
    incoming = _work_package_summary(exc.incoming) if isinstance(exc.incoming, dict) else {
        "date": str(exc.incoming or ""), "source": "UPLOAD", "revnr": ""
    }
    latest_date = existing[0].get("date") if existing else None
    incoming_dt = _parse_wp_date(incoming.get("date"))
    latest_dt = _parse_wp_date(latest_date)
    data = {
        "confirmation_required": True,
        "identity": {"reg": exc.reg, "description": exc.description},
        "existing": existing,
        "incoming": incoming,
        "latest_existing_date": latest_date,
        "incoming_is_newer": bool(incoming_dt and latest_dt and incoming_dt >= latest_dt),
    }
    return api_error(str(exc), "CONFIRM_REPLACE_REQUIRED", 409, data=data)


def _classify_package(wp):
    """判断工作包列表行状态：warning(过期≤2天灰色) / danger(未来4天内红色) / normal。

    过期 >2 天的工作包在调用前已被删除，故此处不再有 expired 分支。
    """
    wp_date = _parse_wp_date(wp.get("date", ""))
    if not wp_date:
        return "normal"
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    diff = (wp_date - today).days
    if diff < 0:
        return "warning"
    if diff <= 4:
        return "danger"
    return "normal"


def _parse_and_save_file(f, label):
    """解析上传的 Excel 文件，返回 (items, aircraft_info)
    如失败抛出 ValidationError
    """
    if not f or not f.filename:
        return [], {}
    validate_file_extension(f.filename, {"xlsx"}, label=f"{label}清单")
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = os.path.join(tmp_dir, f"{label}.xlsx")
        f.save(tmp_path)
        result = parse_worklist(tmp_path, label)
    return result["items"], result["aircraft_info"]


# ======================== 路由 ========================


@packages_bp.route("/upload", methods=["GET", "POST"])
def upload():
    """上传工作清单并匹配"""
    if request.method == "POST":
        return _handle_upload_post()
    store = current_app.extensions['store']
    work_packages = store.get_work_packages()

    # 自动删除过期>2天的工作包，并标记状态
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    filtered = []
    for wp in work_packages:
        wp_date = _parse_wp_date(wp.get("date", ""))
        if wp_date and (today - wp_date).days > 2:
            deleted = delete_work_package_tree(
                store, wp["package_id"], reason="expired", output_dir=OUTPUT_DIR)
            if deleted:
                logger.info("自动清理过期工作包: %s", {
                    k: deleted.get(k) for k in ("package_id", "reg", "description", "date", "reason")
                })
            continue
        wp["status"] = _classify_package(wp)
        wp["cancelled_count"] = sum(
            1 for item in wp.get("all_items", []) if is_cancelled_item(item)
        )
        filtered.append(wp)

    # 工作包版本检查待人工确认作废清单（仍在用的卡才显示，确认后自动消失）
    active_codes = {c.get("task_code", "") for c in store.get_all()}
    pending_cancelled = amro_sync.pending_cancel_confirmations("package_version", active_codes)

    return render_template("packages/upload.html", work_packages=filtered,
                           amro_pkg_query=amro_sync.get_last_package_query(),
                           amro_last_pkg_query=amro_sync.get_last_query_result("package"),
                           amro_last_pkg_ver=amro_sync.get_last_query_result("package_version"),
                           pending_cancelled=pending_cancelled)


def _version_log_rows(store, limit: int = 50) -> list[dict]:
    """card_logs → 工卡版本变动清单行（时间|工卡号|工卡名称|旧编写日期|新编写日期|操作）。"""
    rows = []
    for l in store.get_version_logs(limit=limit):
        change = next((c for c in l.get("changes", []) if c.get("field") == "write_date"), {})
        rows.append({
            "time": str(l.get("timestamp", ""))[:16].replace("T", " "),
            "task_code": l.get("target_identifier", ""),
            "task_name": l.get("target_name", ""),
            "old": fmt_date10(change.get("old", "")),
            "new": fmt_date10(change.get("new", "")),
            "operation": l.get("operation", ""),
        })
    return rows


def _handle_upload_post():
    """处理上传 POST 请求逻辑"""
    store = current_app.extensions['store']
    confirm_replace = request.form.get("confirm_replace") == "1"
    routine_file = request.files.get("routine_file")
    other_file = request.files.get("other_file")

    if not routine_file and not other_file:
        raise ValidationError("请至少上传一个文件", "NO_FILE")

    all_items = []
    info_list = []
    errors = []

    for f, label in [(routine_file, "例行"), (other_file, "其他")]:
        if not f or not f.filename:
            continue
        try:
            items, info = _parse_and_save_file(f, label)
            all_items.extend(items)
            if info:
                info_list.append(info)
        except (ValidationError, WorklistError) as e:
            msg = e.message if hasattr(e, "message") else str(e)
            errors.append(f"{label}清单: {msg}")
        except Exception:
            errors.append(f"{label}清单解析失败")
            logger.exception(f"解析{label}清单异常")

    if errors:
        for err in errors:
            logger.warning("上传错误: %s", err)
        if not all_items:
            raise ValidationError("；".join(errors), "PARSE_FAILED")
        # 部分成功：仅警告不阻断

    aircraft_info = merge_aircraft_info(info_list) if info_list else {}

    cat_order = {c: i for i, c in enumerate(CATEGORIES)}
    all_items.sort(key=lambda x: cat_order.get(x.get("category", ""), 99))


    package_data = {
        "reg": aircraft_info.get("reg", ""),
        "description": aircraft_info.get("description", ""),
        "date": aircraft_info.get("date", datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d")),
        "aircraft_info": aircraft_info,
        "all_items": all_items,
    }
    try:
        package_data = _persist_package(store, package_data, confirm_replace=confirm_replace)
    except WorkPackageReplaceConfirmationRequired as e:
        return _replace_confirmation_response(e)
    except WorkPackageLimitError as e:
        # 工作包数量上限：拒绝而非静默丢弃（否则前端报成功、预览 404）
        raise ValidationError(str(e), "PKG_LIMIT_REACHED") from e
    except ValueError as e:
        # 空键护栏：机号+描述均缺失拒绝入库（沿用上传校验错误通道）
        raise ValidationError(str(e), "PKG_META_MISSING") from e

    if is_ajax():
        return api_success(data={"package_id": package_data.get("package_id")},
                           message="工作包上传成功")
    flash("工作包上传成功，点击工作包即可匹配生成", "success")
    return redirect("/upload")


def _persist_package(store, package_data: dict, *, confirm_replace: bool = False) -> dict:
    """工作包入库：只保存原始清单行，匹配与派生统计延后到「重新匹配」。

    同机号同描述已有旧包时，必须 confirm_replace=True 才整组覆盖。
    """
    reg = str(package_data.get("reg", "")).strip()
    description = str(package_data.get("description", "")).strip()
    matches = store.find_work_package_identity(reg, description) if reg and description else []
    if matches and not confirm_replace:
        info = package_data.get("aircraft_info") or {}
        incoming = {
            "date": package_data.get("date") or info.get("date") or "",
            "source": "UPLOAD",
            "revnr": info.get("package") or "",
        }
        raise WorkPackageReplaceConfirmationRequired(reg, description, matches, incoming)

    package_data.pop("matched", None)
    package_data.pop("new_cards", None)
    package_data.pop("cancelled", None)
    package_data.pop("cancelled_count", None)
    package_data.pop("routine_count", None)
    package_data.pop("other_count", None)
    package_data["is_matched"] = False
    package_data["generated_at"] = None

    old_package_ids = [str(wp.get("package_id")) for wp in matches if wp.get("package_id")]
    if matches and confirm_replace:
        store.replace_work_package_identity(reg, description, package_data)
        delete_work_package_artifacts(old_package_ids)
    else:
        store.save_work_package(package_data)
    return package_data


@packages_bp.route("/packages/<package_id>/rematch", methods=["POST"])
def package_rematch(package_id):
    """重新匹配工作包中的工卡（数据库更新后刷新匹配状态）"""
    store = current_app.extensions['store']
    pkg_data = store.get_work_package(package_id)
    if not pkg_data:
        raise NotFoundError("工作包不存在")

    service = current_app.extensions['card_service']
    pkg_data = apply_match(pkg_data, store, service)
    try:
        store.save_work_package(pkg_data)
    except WorkPackageLimitError as e:
        return api_error(str(e), "PKG_LIMIT_REACHED", 409)

    message = "重新匹配完成"
    if is_ajax():
        return api_success(message=message)
    flash(message, "success")
    return redirect("/upload")


def _amro_err(kind, exc=None):
    """AMRO 端点统一错误响应（error_code 对齐 inventory_bp 约定）。

    session: 前置登录检查未过 → 401 P8
    busy:    全局查询互斥冲突 → 409 统一 busy 文案
    amro:    AMRO 请求/异常 → 502
    """
    if kind == "session":
        return api_error(MESSAGES["P8"], "LOGIN_EXPIRED", 401)
    if kind == "busy":
        return api_error(amro_sync.query_busy_message()
                         or "已有查询任务进行中，请等待完成后再查询", "QUERY_BUSY", 409)
    if kind == "amro":
        # 详细异常已在路由侧 logger.exception 记录；不把 httpx/URL/内部路径直接返回浏览器。
        logger.warning("AMRO 上游请求失败: %s", exc)
        return api_error("AMRO 请求失败，请检查登录状态或网络后重试", "AMRO_ERROR", 502)
    raise ValueError(f"未知 AMRO 错误类型: {kind}")


# ======================== AMRO 直读（v3.5.0） ========================

@packages_bp.route("/packages/amro-list", methods=["GET", "POST"])
def amro_package_list():
    """AMRO 任务接收包列表（BM_TSK_LIST，baseCode=KM01，不过滤日期窗）。"""
    if not amro_sync.require_amro_session():
        return _amro_err("session")
    svc = current_app.extensions["inventory_service"]
    cookies = (svc.session_store.load() or {}).get("cookies", {})

    async def _inner():
        async with amro.amro_client() as client:
            return await amro_sync.list_amro_packages(client, cookies)

    try:
        with amro_sync.query_slot("查询工作包"):
            packages = asyncio.run(_inner())
    except amro_sync.QueryBusyError:
        return _amro_err("busy")
    except AmroSessionExpired as e:
        return api_error(str(e), "LOGIN_EXPIRED", 401)
    except (httpx.HTTPError, RuntimeError) as e:
        logger.exception("AMRO 包列表拉取失败")
        return _amro_err("amro", e)
    amro_sync.save_last_query_result("package", "查询工作包",
                                     f"获取到 {len(packages)} 个任务包",
                                     output_dir=OUTPUT_DIR)
    return api_success(data={"packages": packages,
                             "fetched_at": amro_sync.get_last_package_query().get("fetched_at", "")})


@packages_bp.route("/packages/amro-fetch", methods=["POST"])
def amro_package_fetch():
    """revnr + header（BM_TSK_LIST 选中行）→ 拉两清单 → 入库 → package_id（同步请求）。"""
    if not amro_sync.require_amro_session():
        return _amro_err("session")
    revnr = (request.form.get("revnr") or "").strip()
    if not revnr:
        raise ValidationError("缺少包号 revnr", "NO_REVNR")
    confirm_replace = request.form.get("confirm_replace") == "1"
    header_row = None
    raw_header = request.form.get("header", "")
    if raw_header:
        try:
            header_row = json.loads(raw_header)
        except (ValueError, TypeError):
            header_row = None
    store = current_app.extensions["store"]
    service = current_app.extensions["card_service"]
    svc = current_app.extensions["inventory_service"]
    cookies = (svc.session_store.load() or {}).get("cookies", {})

    async def _inner():
        async with amro.amro_client() as client:
            return await amro_sync.import_amro_package(store, client, cookies, revnr, service,
                                                       header_row=header_row,
                                                       confirm_replace=confirm_replace)

    try:
        with amro_sync.query_slot("查询工作包"):
            summary = asyncio.run(_inner())
    except amro_sync.QueryBusyError:
        return _amro_err("busy")
    except WorkPackageReplaceConfirmationRequired as e:
        return _replace_confirmation_response(e)
    except WorkPackageLimitError as e:
        return api_error(str(e), "PKG_LIMIT_REACHED", 409)
    except ValueError as e:
        # 空键护栏：AMRO 包头缺机号与描述，拒绝入库
        return api_error(str(e), "PKG_META_MISSING", 400)
    except AmroSessionExpired as e:
        return api_error(str(e), "LOGIN_EXPIRED", 401)
    except (httpx.HTTPError, RuntimeError) as e:
        logger.exception("AMRO 工作包 %s 导入失败", revnr)
        return _amro_err("amro", e)
    message = (f"工作包 {revnr} 已导入：共 {summary['items']} 张工卡"
               "（请点击「重新匹配」后查看预览）")
    return api_success(data=summary, message=message)


@packages_bp.route("/packages/amro-version-logs")
def amro_version_logs():
    """版本变动日志（card_logs 筛选视图，倒序最近 50 条）。"""
    logs = _version_log_rows(current_app.extensions["store"])
    return api_success(data={"logs": logs})


@packages_bp.route("/packages/<package_id>/amro-version-check", methods=["POST"])
def package_amro_version_check(package_id):
    """检查工作包工卡版本（后台线程，前端轮询状态）：实时比对包内工卡 → 更新版本 → 生成逐包改版清单。

    长任务移出请求线程，避免 gunicorn 120s 杀请求；前端轮询 /amro-version-status 取进度。
    """
    if not amro_sync.require_amro_session():
        return _amro_err("session")
    store = current_app.extensions["store"]
    pkg_data = store.get_work_package(package_id)
    if not pkg_data:
        raise NotFoundError("工作包不存在")
    session_store = current_app.extensions["inventory_service"].session_store
    if not amro_sync.start_package_version_check(store, session_store, package_id, pkg_data):
        return _amro_err("busy")
    return api_success(data={"started": True})


@packages_bp.route("/packages/amro-version-status")
def package_amro_version_status():
    """逐包工卡版本检查进度/简要结果（全局内存态，前端轮询/恢复加载）。"""
    return api_success(data=amro_sync.get_query_status("package_version"))
