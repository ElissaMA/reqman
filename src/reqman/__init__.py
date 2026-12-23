"""ReqMan定检准备系统 — Flask 应用工厂"""

import gzip
import logging
import time

from flask import Flask, jsonify, request

from .config import (
    AMRO_COOKIE_FILE,
    AMRO_MAX_CONCURRENT,
    BASE_DIR,
    DB_FILE,
    MAX_CONTENT_LENGTH,
    SECRET_KEY,
    VERSION,
)
from .utils.openpyxl_patch import apply_patches

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ---------- 请求日志中间件（增强版） ----------
class RequestLogMiddleware:
    """记录每次请求的方法、路径、状态码和耗时，标记慢请求"""

    def __init__(self, app):
        self.app = app
        self.slow_threshold = 2.0  # 超过 2 秒标记为慢请求

    def __call__(self, environ, start_response):
        method = environ.get("REQUEST_METHOD", "")
        path = environ.get("PATH_INFO", "")

        # 跳过静态资源，但仍需透传 WSGI 迭代器内容。
        # __call__ 是生成器函数，直接 return 会把 FileWrapper 放入 StopIteration.value，
        # 导致静态响应只有 Content-Length 而没有实际 body。
        if path.startswith("/static/"):
            wsgi_iter = self.app(environ, start_response)
            try:
                yield from wsgi_iter
            finally:
                if hasattr(wsgi_iter, "close"):
                    wsgi_iter.close()
            return

        start = time.time()
        response_size = [0]

        def _start_response(status, headers, *args):
            elapsed = time.time() - start
            status_code = status.split()[0] if status else "?"
            size_info = ""
            if response_size[0]:
                size_info = f" [{response_size[0]:,}B]"
            log_msg = f"[{elapsed:.3f}s]{size_info} {method} {path} -> {status_code}"
            if elapsed >= self.slow_threshold:
                logger.warning("SLOW [%.3fs] %s %s -> %s", elapsed, method, path, status_code)
            else:
                logger.info(log_msg)
            return start_response(status, headers, *args)

        def _write_data(data):
            response_size[0] += len(data)
            return data

        # 包装 start_response 以拦截 Content-Length
        def _start_response_with_size(status, headers, *args):
            for h_name, h_val in headers or []:
                if h_name.lower() == "content-length":
                    try:
                        response_size[0] = int(h_val)
                    except (ValueError, TypeError):
                        pass
                    break
            return _start_response(status, headers, *args)

        wsgi_iter = self.app(environ, _start_response_with_size)
        try:
            for data in wsgi_iter:
                yield _write_data(data)
        finally:
            if hasattr(wsgi_iter, 'close'):
                wsgi_iter.close()


def create_app(db_file=None, cookie_file=None):
    """应用工厂。

    db_file / cookie_file 为可选路径覆写（测试隔离用）；缺省走 config 默认路径。
    覆写经参数显式传入而非改 config 模块属性——config 常量在包 import 时已绑定，
    事后改属性对本函数无效（旧集成测试的真实库泄漏即源于此）。
    """
    app = Flask(__name__, template_folder="templates", static_folder="static", static_url_path="/static")
    app.secret_key = SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
    app.config["VERSION"] = VERSION

    # openpyxl 猴子补丁
    apply_patches(BASE_DIR)

    # 依赖注入
    from .models.json_store import JsonStore
    from .services.card_service import CardService
    from .services.connectors.session import LoginSessionStore
    from .services.inventory_service import InventoryService

    store = JsonStore(str(db_file or DB_FILE))
    app.extensions["store"] = store
    app.extensions["card_service"] = CardService(store)
    app.extensions["inventory_service"] = InventoryService(
        LoginSessionStore(str(cookie_file or AMRO_COOKIE_FILE)),
        max_concurrent=AMRO_MAX_CONCURRENT,
    )
    logger.info("依赖注入完成：store + card_service + inventory_service")

    # 蓝图
    from .blueprints.cards_bp import cards_bp
    from .blueprints.generate_bp import generate_bp
    from .blueprints.guide_bp import guide_bp
    from .blueprints.inventory_bp import inventory_bp
    from .blueprints.logs_bp import bp as logs_bp
    from .blueprints.packages_bp import packages_bp

    app.register_blueprint(cards_bp)
    app.register_blueprint(packages_bp)
    app.register_blueprint(generate_bp)
    app.register_blueprint(guide_bp)
    app.register_blueprint(logs_bp)
    app.register_blueprint(inventory_bp)

    # 根路由
    @app.route("/")
    def index():
        from flask import redirect
        return redirect("/upload")

    @app.get("/healthz")
    def healthz():
        """轻量存活探针：不访问数据库、AMRO 或外部网络，避免被鉴权/依赖状态影响。"""
        return jsonify(status="ok")

    # API 规范文档端点
    @app.route("/api/spec")
    def api_spec():
        from .api_docs import get_openapi_spec
        return jsonify(get_openapi_spec())

    # 统一错误处理（支持 JSON 和 HTML 两种模式）
    from .utils.error_handlers import register_error_handlers
    register_error_handlers(app)

    # 跨站写防护：浏览器跨站表单/fetch POST 必带 Origin（或 Referer），
    # 非同源一律 403；无 Origin/Referer 的非浏览器客户端（curl/脚本/测试）不受影响。
    from urllib.parse import urlparse

    from .utils.response import api_error

    @app.before_request
    def reject_cross_origin_writes():
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        origin = request.headers.get("Origin")
        source = urlparse(origin) if origin else None
        if source is None:
            referer = request.headers.get("Referer", "")
            source = urlparse(referer) if referer else None
        if source is not None and source.netloc and source.netloc != request.host:
            return api_error("跨站写入请求已拦截（来源非本站）", "CSRF_BLOCKED", 403)
        return None

    # 请求日志中间（增强版）
    app.wsgi_app = RequestLogMiddleware(app.wsgi_app)

    # 全局 no-cache：确保浏览器始终加载最新页面/JS（静态文件除外）
    @app.after_request
    def add_no_cache_headers(response):
        if not response.headers.get("Cache-Control") and \
           not (response.mimetype in ("text/css", "application/javascript") or
                request.path.startswith("/static/")):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    # gzip 压缩（V3.8.1）：零依赖实现，作为 Nginx gzip 的兜底。
    # 工卡列表页原始 1578KB，压缩后仅 108KB（压缩率 7%）——HTML 表格标签
    # 高度重复，压缩是列表页体积问题最有效的解法。Nginx 已开 gzip 时，
    # 此处检测到 Content-Encoding 即跳过，不会重复压缩。
    _GZIP_TYPES = frozenset({
        "text/html", "text/css", "text/plain", "text/xml",
        "application/json", "application/javascript",
        "application/xml", "application/xhtml+xml", "image/svg+xml",
    })

    @app.after_request
    def compress_response(response):
        if response.headers.get("Content-Encoding"):
            return response                      # 已被上游压缩
        if response.direct_passthrough or response.status_code < 200 \
                or response.status_code >= 300:
            return response
        if response.mimetype not in _GZIP_TYPES:
            return response
        if not (request.accept_encodings["gzip"] > 0):
            return response
        data = response.get_data()
        if len(data) < 1024:                     # 小响应压缩收益不抵开销
            return response
        compressed = gzip.compress(data, 6)
        if len(compressed) >= len(data):
            return response
        response.set_data(compressed)
        response.headers["Content-Encoding"] = "gzip"
        response.headers["Content-Length"] = str(len(compressed))
        response.vary.add("Accept-Encoding")
        return response

    @app.context_processor
    def inject_manual_meta():
        """参考手册类型元数据：Python 是唯一来源。

        章节号输入框的提示（placeholder / title）与类型显示名单一来源。
        已不再注入 pattern —— 严格格式校验已取消（格式由导出时首条匹配兜底）。模板直接取这三个变量；
        base.html 另将其序列化给 JS，供切换类型与动态加行时使用。
        """
        from .services.manual_chapter import TYPE_HINT, TYPE_LABEL, TYPE_PLACEHOLDER
        return {
            "manual_hint": TYPE_HINT,
            "manual_placeholder": TYPE_PLACEHOLDER,
            "manual_labels": TYPE_LABEL,
        }

    logger.info("应用初始化完成")
    return app
