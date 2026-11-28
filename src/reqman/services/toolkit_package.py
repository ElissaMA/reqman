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

PROTOCOL_LOGIN = "ReqManLogin"
PROTOCOL_MANUALS = "ReqManManuals"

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
        "rem ===== 公共运行环境安装（被 start_login.bat / start_manuals.bat 调用）=====\r\n"
        "rem 已就绪则直接返回；返回码非 0 表示环境不可用\r\n"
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
        "rem venv 有效性校验（防拷贝 .runtime 后 trampoline 失效）\r\n"
        "if not exist .runtime\\venv\\Scripts\\python.exe goto :install\r\n"
        ".runtime\\venv\\Scripts\\python --version >nul 2>&1\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [环境异常] 检测到损坏的运行环境，正在重建...\r\n"
        "    rmdir /s /q .runtime\r\n"
        "    goto :install\r\n"
        ")\r\n"
        "exit /b 0\r\n"
        "\r\n"
        ":install\r\n"
        "echo [首次使用] 正在自动安装运行环境，请稍候（约 1-2 分钟）...\r\n"
        "if exist \"%USERPROFILE%\\.local\\bin\\uv.exe\" set \"UV=%USERPROFILE%\\.local\\bin\\uv.exe\"\r\n"
        "if not defined UV where uv >nul 2>nul && set \"UV=uv\"\r\n"
        "if not defined UV (\r\n"
        "    echo [下载 uv] 正在从镜像源下载 uv...\r\n"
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
        "        echo [备用源] 镜像源不可达，改用 GitHub 官方下载 uv...\r\n"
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
        "echo [安装 Python] 正在准备 Python 3.11...\r\n"
        "\"%UV%\" python install 3.11\r\n"
        "if errorlevel 1 goto :fail\r\n"
        "\"%UV%\" venv .runtime\\venv --seed\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [提示] seed 失败，改用最小 venv...\r\n"
        "    \"%UV%\" venv .runtime\\venv\r\n"
        "    if errorlevel 1 goto :fail\r\n"
        ")\r\n"
        "echo [安装依赖] 正在安装 httpx / playwright...\r\n"
        "\"%UV%\" pip install --python .runtime\\venv\\Scripts\\python.exe httpx playwright\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [备用源] 阿里云镜像不可达，改用清华镜像...\r\n"
        "    set \"UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple/\"\r\n"
        "    \"%UV%\" pip install --python .runtime\\venv\\Scripts\\python.exe httpx playwright\r\n"
        "    if errorlevel 1 goto :fail\r\n"
        ")\r\n"
        ".runtime\\venv\\Scripts\\python -c \"import httpx, playwright\"\r\n"
        "if errorlevel 1 (\r\n"
        "    echo [提示] 依赖校验失败，正在重装...\r\n"
        "    \"%UV%\" pip install --python .runtime\\venv\\Scripts\\python.exe --force-reinstall playwright\r\n"
        "    if errorlevel 1 goto :fail\r\n"
        ")\r\n"
        "echo [环境就绪] 运行环境安装完成。\r\n"
        "exit /b 0\r\n"
        "\r\n"
        ":fail\r\n"
        "echo [安装失败] 请检查网络后重试；若持续失败请联系管理员。\r\n"
        "exit /b 1\r\n"
    )


def _register_protocol_bat() -> str:
    """一次性注册两个协议（指向本目录，解压任意位置有效）。"""
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "rem 一次性注册两个本地协议：AMRO 登录 + 参考手册导出\r\n"
        "rem 两个协议各自独立，不会互相覆盖；重复运行会更新为本目录路径\r\n"
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_LOGIN}" /ve /d "URL:{PROTOCOL_LOGIN} Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_LOGIN}" /v "URL Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_LOGIN}\\shell\\open\\command" /ve /d "\\"%~dp0start_login.bat\\" \\"%%1\\"" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_MANUALS}" /ve /d "URL:{PROTOCOL_MANUALS} Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_MANUALS}" /v "URL Protocol" /f\r\n'
        f'reg add "HKCU\\Software\\Classes\\{PROTOCOL_MANUALS}\\shell\\open\\command" /ve /d "\\"%~dp0start_manuals.bat\\" \\"%%1\\"" /f\r\n'
        "if errorlevel 1 (\r\n"
        "    echo.\r\n"
        "    echo [注册失败] 如杀毒软件拦截，请允许本次操作后重试\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        ")\r\n"
        "echo.\r\n"
        "echo 已注册两个协议，均指向本目录：\r\n"
        "echo   ReqManLogin   -^> start_login.bat    （AMRO 一键登录）\r\n"
        "echo   ReqManManuals -^> start_manuals.bat  （参考手册导出）\r\n"
        "echo.\r\n"
        "echo [位置提醒] 若以后移动或删除本文件夹，协议会失效，需重新运行本文件\r\n"
        "echo [环境准备] 现在开始准备运行环境（首次约 1-2 分钟）...\r\n"
        "call \"%~dp0install.bat\"\r\n"
        "if errorlevel 1 (\r\n"
        "    echo.\r\n"
        "    echo [环境准备失败] 协议已注册，但运行环境未就绪；请检查网络后重新运行本文件\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        ")\r\n"
        "echo.\r\n"
        "echo [全部完成] 可以回到浏览器使用「登录 AMRO」与「下载参考手册」了。\r\n"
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
        "    echo [环境未就绪] 参考手册导出无法启动，请先运行 register_protocol.bat\r\n"
        "    echo.\r\n"
        "    echo 按任意键关闭本窗口...\r\n"
        "    pause >nul\r\n"
        "    exit /b 1\r\n"
        ")\r\n"
        "echo [已启动参考手册导出] 请在下方窗口查看进度\r\n"
        ".runtime\\venv\\Scripts\\python.exe main.py --protocol-url \"%~1\"\r\n"
        "set \"RC=!errorlevel!\"\r\n"
        "rem 窗口不再自动关闭：保留结果供查看，手工按键退出\r\n"
        "if not \"!RC!\"==\"0\" echo [导出未完成] 请查看上方错误信息\r\n"
        "echo.\r\n"
        "echo 按任意键关闭本窗口...\r\n"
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

3. 看到「[全部完成]」即可关闭窗口，回到浏览器使用。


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
    """取要打进配置包的 AirNavX 凭据：环境变量优先，其次项目根 .access_code。

    打进包根后用户解压即可直接导出，无需自己新建凭据文件。
    未配置时返回空串——不阻断打包，由本地工具按候选路径继续查找。
    """
    from ..config import AIRNAV_ACCESS_CODE, AIRNAV_ACCESS_CODE_FILE

    if AIRNAV_ACCESS_CODE.strip():
        return AIRNAV_ACCESS_CODE.strip()
    try:
        if AIRNAV_ACCESS_CODE_FILE.is_file():
            return AIRNAV_ACCESS_CODE_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return ""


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
        # 参考手册导出
        for name in ("main.py", "browser.py", "urlclean.py"):
            zf.writestr(name, (tool_dir / name).read_text(encoding="utf-8"))
        zf.writestr("start_manuals.bat", _start_manuals_bat())
    buf.seek(0)
    return buf.getvalue()
