"""生成「参考手册导出」本地工具配置包（ZIP）。

与 AMRO 一键登录配置包同构：解压 → 运行 register_protocol.bat（注册
ReqManManuals:// 协议）→ 之后网页下拉点专业即自动唤起本地工具。
服务器只提供 ZIP，不执行爬取。
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

PROTOCOL_NAME = "ReqManManuals"


def _protocol_bat() -> str:
    """注册 ReqManManuals:// 协议（独立于 ReqManLogin，互不覆盖）。"""
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "rem 一次性注册 ReqManManuals:// 参考手册导出协议（指向本目录 start_manuals.bat）\r\n"
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_NAME}" /ve /d "URL:{PROTOCOL_NAME} Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_NAME}" /v "URL Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_NAME}\\shell\\open\\command" /ve /d "\\"%~dp0start_manuals.bat\\" \\"%%1\\"" /f\r\n'
        "echo.\r\n"
        "echo 已注册参考手册导出协议，指向: %~dp0start_manuals.bat\r\n"
        "echo（若此前已注册过，本次会覆盖旧指向；换目录或重新下载配置包后必须重跑本文件）\r\n"
        "echo.\r\n"
        "echo 注册完成。之后在需求单预览页「下载参考手册」下拉选择专业即可自动导出。\r\n"
        "pause\r\n"
    )


def _start_bat() -> str:
    """自带运行时：首次运行自动建 .runtime 环境并安装依赖，之后直接复用。

    与 AMRO 登录包同构——目标机可能没有 python 或 PATH 不含它，硬调 `python`
    会让协议唤起后窗口一闪而过、用户看不到任何错误。
    """
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal enabledelayedexpansion\r\n"
        "cd /d \"%~dp0\"\r\n"
        "rem 协议 URL 原样透传给 main.py，由 Python 解析（BAT 内字符串处理易出错）\r\n"
        "set \"PY=.runtime\\venv\\Scripts\\python.exe\"\r\n"
        "if not exist \"!PY!\" (\r\n"
        "    echo [首次运行] 正在准备运行环境，约需 1-2 分钟...\r\n"
        "    where python >nul 2>&1 && (python -m venv .runtime\\venv --seed) || (goto :nopython)\r\n"
        "    if not exist \"!PY!\" goto :nopython\r\n"
        "    set \"PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple\"\r\n"
        "    set \"PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1\"\r\n"
        "    \"!PY!\" -m pip install --quiet --upgrade pip\r\n"
        "    \"!PY!\" -m pip install --quiet httpx playwright\r\n"
        ")\r\n"
        "echo [已启动参考手册导出] 请在下方窗口查看进度\r\n"
        "\"!PY!\" main.py --protocol-url \"%~1\"\r\n"
        "set \"RC=!errorlevel!\"\r\n"
        "if not \"!RC!\"==\"0\" (\r\n"
        "    echo [导出未完成] 请查看上方错误信息，本窗口将在 15 秒后关闭\r\n"
        "    timeout /t 15 /nobreak >nul\r\n"
        ")\r\n"
        "exit /b !RC!\r\n"
        "\r\n"
        ":nopython\r\n"
        "echo [错误] 未检测到 Python 3.10+，请先安装后重试：https://www.python.org/downloads/\r\n"
        "timeout /t 20 /nobreak >nul\r\n"
        "exit /b 1\r\n"
    )


README = """ReqMan 参考手册导出工具
========================

用途：把需求单预览页「下载参考手册」下拉选中的专业，按工作包内的
工卡 / 工卡组逐条抓取 AirNavX 手册网页并导出 PDF 到本地。
配套服务器：%(server)s

前提
----
1. 本机可访问 AirNavX（公司网络/VPN）。
2. 已获得目标系统授权；生成的 PDF 含受控航空维修资料，勿外传。
3. 项目根存在 .access_code，或设置环境变量 AIRNAV_ACCESS_CODE
   （内容为 AirNavX Access code；缺失时运行会明确报错）。

一次性安装
----------
1. 将本文件夹解压到【任意固定位置】（不要删改）。
2. 双击 register_protocol.bat —— 注册 ReqManManuals:// 协议。
3. 之后回到 ReqMan 需求单预览页，点「下载参考手册」选专业即可自动导出。
   （换目录或重新下载配置包后必须重跑 register_protocol.bat）

首次运行会自动在 .runtime 下创建独立虚拟环境并安装 httpx / playwright，
约需 1-2 分钟；之后直接复用，无需重复安装。

输出
----
桌面 / 定检参考手册（B-1822 45A 发动机）<日期>/
    发动机/<工卡组或工卡号>/<章节号>.pdf
桌面 / 定检参考手册（B-1822 45A 发动机）<日期>.zip

同日重复导出不会覆盖：目录名会自动追加时间后缀。

说明
----
- 只导出当前手册页，不展开子链接。
- 每个 URL 独立成一份 PDF；同构型飞机内容相同属正常现象。
- 不做 PDF 内容校验；页脚会带 TAIL NUMBER - MSN - FSN 供人工确认。
- 首次运行约 5-10 秒/页，请耐心等待窗口输出。
- 部分手册失败不影响其余导出，失败明细列在窗口末尾。
"""

# 本地工具依赖（打进 ZIP 便于手工建环境）
REQUIREMENTS = """# 参考手册导出工具依赖
httpx>=0.27
playwright>=1.40
"""


def build_package(server_url: str) -> bytes:
    """打包本地工具 ZIP（含主程序与协议脚本）。"""
    # 本文件位于 src/reqman/services/，仓库根需上溯 3 层
    tool_dir = Path(__file__).resolve().parents[3] / "tools" / "airnav_pdf"
    if not tool_dir.is_dir():
        raise FileNotFoundError(f"本地工具目录缺失：{tool_dir}")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in ("main.py", "browser.py", "urlclean.py"):
            zf.writestr(name, (tool_dir / name).read_text(encoding="utf-8"))
        zf.writestr("requirements.txt", REQUIREMENTS)
        zf.writestr("start_manuals.bat", _start_bat())
        zf.writestr("register_protocol.bat", _protocol_bat())
        zf.writestr("README.txt", README % {"server": server_url})
    buf.seek(0)
    return buf.getvalue()
