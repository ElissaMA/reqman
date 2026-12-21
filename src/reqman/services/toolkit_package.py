"""生成「配置工具包」——合并 AMRO 登录与参考手册导出为单一 ZIP。

2026-11 合并背景：两者依赖完全相同（httpx + playwright）、共用同一套
~/.local/bin/uv.exe 与 .runtime 环境，分开发放导致用户装两遍、引导两套。
现合并为一个包，一次注册两个协议：

    ReqManLogin://   → start_login.bat     （AMRO 一键登录）
    ReqManManuals:// → start_manuals.bat   （参考手册导出）

环境安装抽到 install.bat，两个启动脚本共用，装一次即可。
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from ..config import TOOLKIT_VERSION

PROTOCOL_LOGIN = "ReqManLogin"
PROTOCOL_MANUALS = "ReqManManuals"
PROTOCOL_UPDATE = "ReqManUpdate"

# 两个工具共同依赖（与 scripts/requirements-login.txt 保持一致）
REQUIREMENTS = """httpx>=0.27
playwright>=1.48
"""


def _install_bat() -> str:
    """公共环境安装器：被 start_login.bat / start_manuals.bat 共同调用。

    逻辑与 scripts/start_login.bat 的 :install 段一致（uv 引导 → 镜像二级回退
    → venv 校验重建），抽出来避免两个包各写一套、行为漂移。
    """
    return (
        "@echo off\r\n"
        "rem ===== Shared runtime installer (called by start_login.bat / start_manuals.bat) =====\r\n"
        "rem Returns immediately when ready; non-zero exit code means unusable\r\n"
        "setlocal enabledelayedexpansion\r\n"
        "cd /d \"%~dp0\"\r\n"
        "set NO_PROXY=*\r\n"
        "set HTTP_PROXY=\r\n"
        "set HTTPS_PROXY=\r\n"
        "set ALL_PROXY=\r\n"
        "set UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple/\r\n"
        "set UV_PYTHON_INSTALL_MIRROR=https://registry.npmmirror.com/-/binary/python-build-standalone/\r\n"
        "set PLAYWRIGHT_DOWNLOAD_HOST=https://registry.npmmirror.com/-/binary/playwright/\r\n"
        "set PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1\r\n"
        "rem Validate venv (copied .runtime may have broken trampolines)\r\n"
        "if not exist .runtime\\venv\\Scripts\\python.exe goto :install\r\n"
        ".runtime\\venv\\Scripts\\python --version >nul 2>&1\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [REPAIR] Broken runtime detected, rebuilding...\r\n"
        "    rmdir /s /q .runtime\r\n"
        "    goto :install\r\n"
        ")\r\n"
        "exit /b 0\r\n"
        "\r\n"
        ":install\r\n"
        "echo [FIRST RUN] Installing runtime, this takes 1-2 minutes...\r\n"
        "if exist \"%USERPROFILE%\\.local\\bin\\uv.exe\" set \"UV=%USERPROFILE%\\.local\\bin\\uv.exe\"\r\n"
        "if not defined UV where uv >nul 2>nul && set \"UV=uv\"\r\n"
        "if not defined UV (\r\n"
        "    echo [DOWNLOAD] Fetching uv from mirror...\r\n"
        "    powershell -ExecutionPolicy Bypass -Command \"$tmp=Join-Path $env:TEMP 'uv_install'; "
        "if(Test-Path $tmp){Remove-Item $tmp -Recurse -Force}; "
        "New-Item -ItemType Directory -Path $tmp | Out-Null; "
        "Invoke-WebRequest -Uri 'https://uv.agentsmirror.com/github/astral-sh/uv/releases/download/0.12.5/uv-x86_64-pc-windows-msvc.zip' "
        "-OutFile (Join-Path $tmp 'uv.zip'); "
        "Expand-Archive -Path (Join-Path $tmp 'uv.zip') -DestinationPath $tmp -Force; "
        "$exe=Get-ChildItem -Path $tmp -Recurse -Filter uv.exe | Select-Object -First 1; "
        "if(-not $exe){exit 1}; "
        "New-Item -ItemType Directory -Path '%USERPROFILE%\\.local\\bin' -Force | Out-Null; "
        "Copy-Item $exe.FullName '%USERPROFILE%\\.local\\bin\\uv.exe' -Force\"\r\n"
        "    if errorlevel 1 (\r\n"
        "        echo [FALLBACK] Mirror unreachable, downloading uv from GitHub...\r\n"
        "        powershell -ExecutionPolicy Bypass -Command \"$tmp=Join-Path $env:TEMP 'uv_install2'; "
        "if(Test-Path $tmp){Remove-Item $tmp -Recurse -Force}; "
        "New-Item -ItemType Directory -Path $tmp | Out-Null; "
        "Invoke-WebRequest -Uri 'https://github.com/astral-sh/uv/releases/download/0.12.5/uv-x86_64-pc-windows-msvc.zip' "
        "-OutFile (Join-Path $tmp 'uv.zip'); "
        "Expand-Archive -Path (Join-Path $tmp 'uv.zip') -DestinationPath $tmp -Force; "
        "$exe=Get-ChildItem -Path $tmp -Recurse -Filter uv.exe | Select-Object -First 1; "
        "if(-not $exe){exit 1}; "
        "New-Item -ItemType Directory -Path '%USERPROFILE%\\.local\\bin' -Force | Out-Null; "
        "Copy-Item $exe.FullName '%USERPROFILE%\\.local\\bin\\uv.exe' -Force\"\r\n"
        "        if errorlevel 1 goto :fail\r\n"
        "    )\r\n"
        "    set \"UV=%USERPROFILE%\\.local\\bin\\uv.exe\"\r\n"
        ")\r\n"
        "\"%UV%\" --version >nul 2>&1\r\n"
        "if errorlevel 1 goto :fail\r\n"
        "echo [PYTHON] Preparing Python 3.11...\r\n"
        "\"%UV%\" python install 3.11\r\n"
        "if errorlevel 1 goto :fail\r\n"
        "\"%UV%\" venv .runtime\\venv --seed\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [NOTICE] Seed failed, falling back to minimal venv...\r\n"
        "    \"%UV%\" venv .runtime\\venv\r\n"
        "    if errorlevel 1 goto :fail\r\n"
        ")\r\n"
        "echo [DEPS] Installing httpx / playwright...\r\n"
        "\"%UV%\" pip install --python .runtime\\venv\\Scripts\\python.exe httpx playwright\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [FALLBACK] Aliyun mirror unreachable, using Tsinghua mirror...\r\n"
        "    set \"UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple/\"\r\n"
        "    \"%UV%\" pip install --python .runtime\\venv\\Scripts\\python.exe httpx playwright\r\n"
        "    if errorlevel 1 goto :fail\r\n"
        ")\r\n"
        ".runtime\\venv\\Scripts\\python -c \"import httpx, playwright\"\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [NOTICE] Dependency check failed, reinstalling...\r\n"
        "    \"%UV%\" pip install --python .runtime\\venv\\Scripts\\python.exe --force-reinstall playwright\r\n"
        "    if errorlevel 1 goto :fail\r\n"
        ")\r\n"
        "echo [READY] Runtime installed successfully.\r\n"
        "exit /b 0\r\n"
        "\r\n"
        ":fail\r\n"
        "echo [FAILED] Check network and retry; contact admin if it keeps failing.\r\n"
        "exit /b 1\r\n"
    )


def _register_protocol_bat() -> str:
    """一次性注册两个协议（指向本目录，解压任意位置有效）。"""
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "rem Register two local protocols: AMRO login + reference manual export\r\n"
        "rem Protocols are independent; re-running updates paths to this folder\r\n"
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_LOGIN}" /ve /d "URL:{PROTOCOL_LOGIN} Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_LOGIN}" /v "URL Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_LOGIN}\\shell\\open\\command" /ve /d "\\"%~dp0start_login.bat\\" \\"%%1\\"" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_MANUALS}" /ve /d "URL:{PROTOCOL_MANUALS} Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_MANUALS}" /v "URL Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_MANUALS}\\shell\\open\\command" /ve /d "\\"%~dp0start_manuals.bat\\" \\"%%1\\"" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_UPDATE}" /ve /d "URL:{PROTOCOL_UPDATE} Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_UPDATE}" /v "URL Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_UPDATE}\\shell\\open\\command" /ve /d "\\"%~dp0update_toolkit.bat\\" \\"%%1\\"" /f\r\n'
        "if errorlevel 1 (\r\n"
        "    echo.\r\n"
        "    echo [FAILED] If antivirus blocked it, allow the operation and retry.\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        ")\r\n"
        "echo.\r\n"
        "echo Registered protocols, pointing to this folder:\r\n"
        "echo   ReqManLogin   -^> start_login.bat    (AMRO login)\r\n"
        "echo   ReqManManuals -^> start_manuals.bat  (reference manuals)\r\n"
        "echo   ReqManUpdate  -^> update_toolkit.bat (toolkit updater)\r\n"
        "echo.\r\n"
        "echo [NOTE] Moving or deleting this folder breaks the protocols; re-run this file.\r\n"
        "echo [SETUP] Preparing runtime (1-2 minutes on first run)...\r\n"
        "call \"%~dp0install.bat\"\r\n"
        "if errorlevel 1 (\r\n"
        "    echo.\r\n"
        "    echo [FAILED] Protocols registered but runtime not ready. Check network and re-run.\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        ")\r\n"
        "echo.\r\n"
        "echo [DONE] Ready. Go back to the browser: Login AMRO / Reference manuals.\r\n"
        "pause\r\n"
    )


def _start_manuals_bat() -> str:
    """参考手册导出启动：先确保环境，再把协议 URL 透传给 main.py。"""
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal enabledelayedexpansion\r\n"
        "cd /d \"%~dp0\"\r\n"
        "call \"%~dp0install.bat\"\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [ERROR] Environment not ready. Run register_protocol.bat first.\r\n"
        "    echo.\r\n"
        "    echo Press any key to close this window...\r\n"
        "    pause >nul\r\n"
        "    exit /b 1\r\n"
        ")\r\n"
        "echo [START] Exporting reference manuals. See progress below.\r\n"
        ".runtime\\venv\\Scripts\\python.exe main.py --protocol-url \"%~1\"\r\n"
        "set \"RC=!errorlevel!\"\r\n"
        "rem Window stays open so the result can be read; close it manually.\r\n"
        "if not \"!RC!\"==\"0\" echo [NOTICE] Export not completed. See messages above.\r\n"
        "echo.\r\n"
        "echo Press any key to close this window...\r\n"
        "pause >nul\r\n"
        "exit /b !RC!\r\n"
    )


README = """ReqMan 配置工具包
==================

一次安装，同时启用两项本地功能：
  1. AMRO 一键登录（网页表头「登录 AMRO」按钮）
  2. 参考手册 PDF 导出（预览页「下载参考手册」下拉选专业）

配套服务器：%(server)s


三步安装
--------
1. 解压到【固定目录】
   建议 D:\\ReqMan工具包\\ —— 装好后不要移动或删除，否则协议失效需重装。

2. 双击 register_protocol.bat
   - 注册两个本地协议（AMRO 登录 + 参考手册导出）
   - 自动准备运行环境（首次约 1-2 分钟，需联网）
   - 若杀毒软件拦截，选择「允许」

"echo [DONE] Ready. Go back to the browser: Login AMRO / Reference manuals.\r\n"


配置完成后怎么用
----------------
· 登录 AMRO：点网页表头的「登录 AMRO」，按提示在浏览器完成登录。
· 下载参考手册：在需求单预览页点「下载参考手册」，选择专业，
  本地会自动弹出窗口导出 PDF 到桌面。


前提条件
--------
· 本机可访问 AMRO 与 AirNavX（公司网络 / VPN）
· 已获得目标系统授权；导出的资料含受控航空维修信息，请勿外传
· Windows 10 及以上

说明：AirNavX 登录凭据已随包提供（包根 .access_code），无需自行配置。
      请勿将本文件夹或 .access_code 转发他人。


常见问题
--------
Q: 点击按钮没反应？
A: 协议未注册或工具包被移动。重新双击 register_protocol.bat。

Q: 提示"环境未就绪"？
A: 首次安装需联网下载 Python 与依赖。检查网络后重新运行 register_protocol.bat。

Q: 提示"未找到 AirNavX Access code"？
A: 包根 .access_code 缺失（可能被杀毒软件隔离或手工删除了）。
   重新下载配置工具包并解压，或联系管理员获取凭据后放到包根。

Q: 换电脑 / 重装系统？
A: 重新解压本包并运行 register_protocol.bat；协议是本机注册，无法复制。

Q: 之前装过旧版登录配置包？
A: 直接装本包即可，同名协议会被更新指向；旧文件夹可删除。
"""


def _start_login_bat() -> str:
    """AMRO 登录启动：复用仓库 start_login.bat，但把内嵌安装段换成 install.bat。

    仓库脚本自带一份完整安装逻辑，与本包的 install.bat 重复；
    打进配置包前替换为统一调用，避免两处维护、行为漂移。
    保留 :run 之后的一切（协议参数解析、登录、探活、上传）。
    """
    root = Path(__file__).resolve().parents[3]
    source = (root / "scripts" / "start_login.bat").read_text(encoding="utf-8")
    lines = source.splitlines()

    # 定位 :install 段（从该标签到下一个顶层标签之前）
    start = next(i for i, l in enumerate(lines) if l.strip() == ":install")
    end = next(i for i, l in enumerate(lines[start + 1:], start + 1)
               if l.strip().startswith(":") and l.strip() in (":run", ":fail", ":done", ":nopython"))

    replacement = [
        ":install",
        "call \"%~dp0install.bat\"",
        "if errorlevel 1 goto :fail",
        "",
    ]
    merged = lines[:start] + replacement + lines[end:]
    return "\r\n".join(merged) + "\r\n"


def _resolve_access_code() -> str:
    """取要打进配置包的 AirNavX 凭据。

    优先级：环境变量 > 项目根 .access_code > 内置公开访问码。
    内置值保证用户下载配置包后「解压即用」，无需手工创建凭据文件。
    """
    from ..config import (
        AIRNAV_ACCESS_CODE,
        AIRNAV_ACCESS_CODE_BUILTIN,
        AIRNAV_ACCESS_CODE_FILE,
    )

    if AIRNAV_ACCESS_CODE.strip():
        return AIRNAV_ACCESS_CODE.strip()
    try:
        if AIRNAV_ACCESS_CODE_FILE.is_file():
            code = AIRNAV_ACCESS_CODE_FILE.read_text(encoding="utf-8").strip()
            if code:
                return code
    except OSError:
        pass
    return AIRNAV_ACCESS_CODE_BUILTIN.strip()


def build_toolkit(server_url: str) -> bytes:
    """组装配置工具包 ZIP（登录脚本 + 手册工具 + 公共环境与协议注册）。"""
    root = Path(__file__).resolve().parents[3]
    tool_dir = root / "tools" / "airnav_pdf"
    if not tool_dir.is_dir():
        raise FileNotFoundError(f"参考手册工具目录缺失：{tool_dir}")

    # 复用 inventory_bp 的登录脚本模板（含服务器地址注入，避免两处实现漂移）
    from ..blueprints.inventory_bp import _login_py_template

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # 公共部分
        zf.writestr("install.bat", _install_bat())
        zf.writestr("register_protocol.bat", _register_protocol_bat())
        zf.writestr("requirements.txt", REQUIREMENTS)
        zf.writestr("README.txt", README % {"server": server_url})
        # AirNavX 凭据直接放进包根：解压即用，用户无需自己新建
        access_code = _resolve_access_code()
        if access_code:
            zf.writestr(".access_code", access_code)
        # AMRO 登录
        zf.writestr("amro_login.py", _login_py_template(server_url))
        zf.writestr("start_login.bat", _start_login_bat())
        # 参考手册导出（所有 tools/airnav_pdf 运行时模块都必须显式进包）
        for name in ("main.py", "browser.py", "amro_material.py"):
            zf.writestr(name, (tool_dir / name).read_text(encoding="utf-8"))
        # 章节号归一化/校验逻辑与服务器共用同一份源码，避免两边规则漂移
        chapter_src = Path(__file__).resolve().parents[1] / "services" / "manual_chapter.py"
        if chapter_src.is_file():
            zf.writestr("manual_chapter.py", chapter_src.read_text(encoding="utf-8"))
        zf.writestr("toolkit_version.txt", TOOLKIT_VERSION + "\n")
        zf.writestr("start_manuals.bat", _start_manuals_bat())
        toolkit_dir = root / "tools" / "toolkit"
        update_bat = (toolkit_dir / "update_toolkit.bat").read_text(encoding="utf-8")
        update_bat = update_bat.replace("__SERVER_URL__", server_url)
        update_ps1 = (toolkit_dir / "update_worker.ps1").read_text(encoding="utf-8")
        for name, content in (("update_toolkit.bat", update_bat), ("update_worker.ps1", update_ps1)):
            normalized = content.replace("\r\n", "\n").replace("\n", "\r\n")
            zf.writestr(name, normalized)
    buf.seek(0)
    return buf.getvalue()
