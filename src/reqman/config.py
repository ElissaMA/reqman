"""应用配置管理 — 环境变量驱动 + .env 文件加载"""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE_DIR: Path = Path(__file__).resolve().parents[2]

# 默认仅本机监听(127.0.0.1)；生产暴露须经反向代理(Nginx 等)+认证/防火墙，勿直接公网暴露 0.0.0.0。
HOST: str = os.getenv(
    "SERVER_HOST",
    "0.0.0.0" if os.getenv("FLASK_ENV", "development") == "production" else "127.0.0.1",
)
PORT: int = int(os.getenv("SERVER_PORT", "5001"))
# Werkzeug 调试器存在 RCE 风险；默认关闭，显式 FLASK_DEBUG=1 才开启（仅开发自测）。
DEBUG: bool = os.getenv("FLASK_DEBUG", "0") == "1"

DB_FILE: Path = BASE_DIR / os.getenv("DB_FILE", "data/reqman_db.json")
TEMPLATE_FILE: Path = BASE_DIR / os.getenv("TEMPLATE_FILE", "assets/demand_template.xlsx")
REMINDER_TEMPLATE_FILE: Path = BASE_DIR / os.getenv("REMINDER_TEMPLATE_FILE", "assets/reminder_template.xlsx")
CHECK_TEMPLATE_FILE: Path = BASE_DIR / os.getenv("CHECK_TEMPLATE_FILE", "assets/check_template.xlsx")
TOOLS_TEMPLATE_FILE: Path = BASE_DIR / os.getenv("TOOLS_TEMPLATE_FILE", "assets/tools_template.xlsx")
MATERIALS_TEMPLATE_FILE: Path = BASE_DIR / os.getenv("MATERIALS_TEMPLATE_FILE", "assets/materials_template.xlsx")

CATEGORIES: list[str] = os.getenv(
    "CATEGORIES", "发动机,机体,电子,特检,支援"
).split(",")

# 专业排序优先级（越小越靠前）：报告分组/改版清单分专业共用单一来源
CATEGORY_ORDER: dict[str, int] = {"发动机": 0, "机体": 1, "电子": 2}

# ==================== 开工和收尾构型（自编 GX 工卡）====================
# GX 工卡是自编的构型数据源，不参与工卡检查/作废判定，也不计入预览工卡数，
# 但默认随工作包一起匹配并导出手册、工具、航材。
#
# 命名约定（与飞机库 engine 字段天然对齐，无需映射表）：
#   发动机：GX-{engine}   V2500-A5 → GX-V2500-A5
#                        CFM56-5B → GX-CFM56-5B
#                        PW1100   → GX-PW1100
#   机体/电子/特检：各一张固定卡，暂不按机型细分；特检构型当前编码 GX-TJ
#   （开工和收尾构型-PW，category=特检；V2500/CFM 暂无独立特检构型编码）。
GX_PREFIX = "GX-"
GX_FIXED_CODES: tuple[str, ...] = ("GX-JT", "GX-DZ", "GX-TJ")  # 机体 / 电子 / 特检


TASK_TYPES: list[str] = os.getenv(
    "TASK_TYPES", "A,EO分段,DP项目,20MO,24MO"
).split(",")

USAGE_TYPES: list[str] = ["必须使用", "检查有问题领用"]

REMINDER_TYPES: list[str] = os.getenv(
    "REMINDER_TYPES", "一般提醒,重点提醒"
).split(",")

CONDITIONS: list[str] = [
    "机位用电",
    "定检机位",
    "试大车机位",
    "试大车人员",
    "ELT测试",
    "ATC测试",
    "机库需求",
    "后续航班运行建议",
    "AOG带件情况",
]

# 条件区预填默认值（单一来源）：generate/form.html 预填与后端解析共用，
# 需求单生成时 C/D/G 由表单值覆盖（动态白名单单元格）。
CONDITION_DEFAULTS: list[dict] = [
    {"requirement": "需要", "remark": "", "responsible": "MCC总控、维修支援中队负责"},
    {"requirement": "需要", "remark": "优先514/513，若不是，请通知", "responsible": "MCC负责"},
    {"requirement": "不需要", "remark": "", "responsible": "MCC负责"},
    {"requirement": "不需要", "remark": "", "responsible": "MCC负责"},
    {"requirement": "不需要", "remark": "", "responsible": "MCC负责"},
    {"requirement": "不需要", "remark": "", "responsible": "MCC负责"},
    {"requirement": "不需要", "remark": "", "responsible": "MCC负责"},
    {"requirement": "不需要", "remark": "", "responsible": "MCC负责"},
    {"requirement": "不需要", "remark": "", "responsible": "MCC负责"},
]

SECRET_KEY: str = os.getenv("SECRET_KEY") or os.urandom(24).hex()
MAX_CONTENT_LENGTH: int = 16 * 1024 * 1024

# 应用版本（网页侧栏项目名旁显示）。规则见 CHANGELOG 文件头：
#   第一位（主版本）仅用户决定
#   第二位（大功能）改动前提示用户确认
#   第三位（小版本）每次提交自动 +1
VERSION: str = "3.10.12"

# AMRO 网页端入口：API 根/站点根会呈现登录外壳，已登录会话也需从首页 SPA 进入。
AMRO_WEB_ORIGIN: str = os.getenv("AMRO_WEB_ORIGIN", "https://me.sichuanair.com").rstrip("/")
AMRO_WEB_HOME_URL: str = os.getenv("AMRO_WEB_HOME_URL", f"{AMRO_WEB_ORIGIN}/views/home.shtml")

# 自动创建必要目录
DB_FILE.parent.mkdir(parents=True, exist_ok=True)

# ---------- AMRO 库存查询 ----------
# 只读白名单与端点基座集中在 connectors/amro.py（READONLY_PLUGINS / AMRO_API_BASE），
# 库存实际调用经 query_plugin，此处仅保留配置项。
AMRO_COOKIE_FILE: Path = BASE_DIR / os.getenv("AMRO_COOKIE_FILE", "data/cookie/amro_cookies.json")
AMRO_MAX_CONCURRENT: int = int(os.getenv("AMRO_MAX_CONCURRENT", "10"))
AMRO_LOGIN_VERSION: str = os.getenv("AMRO_LOGIN_VERSION", "5")
# 配置工具包内容版本：工具包运行时文件（tools/airnav_pdf、登录模板等）更新时改日期。
# 本机工具拉 worklist 时上报 tool kit_version.txt；服务器按日期比较并提示页头更新。
TOOLKIT_VERSION: str = os.getenv("TOOLKIT_VERSION", "2026.12.21.2")
# 首个包含 ReqManUpdate 本地更新协议/更新器的工具包版本；旧版只能先手动覆盖一次。
AUTO_UPDATE_PROTOCOL_VERSION: str = os.getenv("AUTO_UPDATE_PROTOCOL_VERSION", "2026.12.21.2")
# 登录脚本 ZIP 注入的公网地址（服务器部署建议配置，保证多用户下载的 ZIP 注入地址一致可达；未配置回退当前访问地址）
AMRO_PUBLIC_URL: str = os.getenv("AMRO_PUBLIC_URL", "").rstrip("/")
# 允许注入到登录脚本的 Host 白名单（逗号分隔，如 "8.137.15.167,reqman.example.com"）。
# 未配置 AMRO_PUBLIC_URL 时用于校验 request.host，避免 Host 头注入把凭证导向外部地址。
AMRO_ALLOWED_HOSTS: list[str] = [h.strip() for h in os.getenv("AMRO_ALLOWED_HOSTS", "").split(",") if h.strip()]

# ---------- AMRO 三域同步（v3.5.0） ----------
AMRO_RATE_SECONDS: float = float(os.getenv("AMRO_RATE_SECONDS", "1"))  # 两次 AMRO 请求最小间隔（秒，2026-09-03 由 2 放宽至 1）
AMRO_AUDIT_FILE: Path = BASE_DIR / os.getenv("AMRO_AUDIT_FILE", "data/amro_audit.jsonl")  # 只读调用审计留痕
AMRO_AC_FLEET: str = os.getenv("AMRO_AC_FLEET", "A320")  # 飞机同步机族过滤（在册判定）
AMRO_BASE_DEFAULT: str = os.getenv("AMRO_BASE_DEFAULT", "KM01")  # 工作包默认基地代码
AMRO_CARD_FLEET: str = os.getenv("AMRO_CARD_FLEET", "A320")  # 工卡版本清单机队筛选（EOJC 已实测支持 fleet）

# 库存查询输出暂存目录（gitignore 已忽略）
OUTPUT_DIR: Path = BASE_DIR / os.getenv("OUTPUT_DIR", "output")

# ---------- AirNavX 参考手册导出 ----------
# AirNavX 站点根地址（唯一来源）：既用于表单校验参考手册地址，也下发给本地工具作登录入口。
# 登录必须走本入口拿会话 Cookie —— 直接打开文档 URL 同样会被 Access code 拦截，
# 因此本地工具不能省掉这一步（实测：全新会话直连文档页会停在登录页）。
# 改 HTTPS 或换域名时只改此环境变量，无需改代码。
AIRNAV_BASE_URL: str = os.getenv(
    "AIRNAV_BASE_URL", "http://tp3.sichuanair.com:8000/airnavx").rstrip("/")
# Access code 凭据来源（服务器构建配置工具包时打进包根，用户解压即可用）。
# 查找优先级：环境变量 > 项目根 .access_code > 下方内置值。
# 内置值让配置工具包「下载即用」，用户无需手工创建凭据文件。
AIRNAV_ACCESS_CODE: str = os.getenv("AIRNAV_ACCESS_CODE", "")
AIRNAV_ACCESS_CODE_FILE: Path = BASE_DIR / ".access_code"
# Airbus AirNavX 站点访问码 —— 公开的站点口令，非用户隐私凭据，
# 内置于此以避免用户每次下载配置包后仍需手工放 .access_code。
# 环境变量与 .access_code 仍可覆盖它（便于临时换码，无需改代码）。
AIRNAV_ACCESS_CODE_BUILTIN: str = "airbus123"

# 自动创建 cookie 目录
AMRO_COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
