@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
set NO_PROXY=*
set HTTP_PROXY=
set HTTPS_PROXY=
set ALL_PROXY=
set UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple/
set UV_PYTHON_INSTALL_MIRROR=https://registry.npmmirror.com/-/binary/python-build-standalone/
set PLAYWRIGHT_DOWNLOAD_HOST=https://registry.npmmirror.com/-/binary/playwright/
set PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
rem Validate venv (copied .runtime may have broken trampolines)
if not exist .runtime\venv\Scripts\python.exe goto :install
.runtime\venv\Scripts\python --version >nul 2>&1
if errorlevel 1 (
    echo [REPAIR] Broken runtime detected, rebuilding...
    rmdir /s /q .runtime
    goto :install
)
goto :run

:install
echo [FIRST RUN] Installing runtime, please wait...
rem Locate uv: installed -> PATH -> download and extract
if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV where uv >nul 2>nul && set "UV=uv"
if not defined UV (
    echo [DOWNLOAD] Fetching uv from mirror...
    powershell -ExecutionPolicy Bypass -Command "$tmp=Join-Path $env:TEMP 'uv_install'; if(Test-Path $tmp){Remove-Item $tmp -Recurse -Force}; New-Item -ItemType Directory -Path $tmp | Out-Null; Invoke-WebRequest -Uri 'https://uv.agentsmirror.com/github/astral-sh/uv/releases/download/0.12.5/uv-x86_64-pc-windows-msvc.zip' -OutFile (Join-Path $tmp 'uv.zip'); Expand-Archive -Path (Join-Path $tmp 'uv.zip') -DestinationPath $tmp -Force; $exe=Get-ChildItem -Path $tmp -Recurse -Filter uv.exe | Select-Object -First 1; if(-not $exe){exit 1}; New-Item -ItemType Directory -Path '%USERPROFILE%\.local\bin' -Force | Out-Null; Copy-Item $exe.FullName '%USERPROFILE%\.local\bin\uv.exe' -Force"
    if errorlevel 1 (
        echo [FALLBACK] Mirror unreachable, downloading uv from GitHub...
        powershell -ExecutionPolicy Bypass -Command "$tmp=Join-Path $env:TEMP 'uv_install2'; if(Test-Path $tmp){Remove-Item $tmp -Recurse -Force}; New-Item -ItemType Directory -Path $tmp | Out-Null; Invoke-WebRequest -Uri 'https://github.com/astral-sh/uv/releases/download/0.12.5/uv-x86_64-pc-windows-msvc.zip' -OutFile (Join-Path $tmp 'uv.zip'); Expand-Archive -Path (Join-Path $tmp 'uv.zip') -DestinationPath $tmp -Force; $exe=Get-ChildItem -Path $tmp -Recurse -Filter uv.exe | Select-Object -First 1; if(-not $exe){exit 1}; New-Item -ItemType Directory -Path '%USERPROFILE%\.local\bin' -Force | Out-Null; Copy-Item $exe.FullName '%USERPROFILE%\.local\bin\uv.exe' -Force"
        if errorlevel 1 goto :fail
    )
    set "UV=%USERPROFILE%\.local\bin\uv.exe"
)
"%UV%" --version >nul 2>&1
if errorlevel 1 goto :fail
rem Install Python 3.11 (works on machines without Python)
"%UV%" python install 3.11
if errorlevel 1 goto :fail
rem Create venv (fall back to minimal venv if seed fails)
"%UV%" venv .runtime\venv --seed
if errorlevel 1 (
    echo [NOTICE] Seed failed, falling back to minimal venv...
    "%UV%" venv .runtime\venv
    if errorlevel 1 goto :fail
)
rem Install deps (2-level mirror: aliyun -> tuna)
"%UV%" pip install --python .runtime\venv\Scripts\python.exe httpx playwright
if errorlevel 1 (
    echo [FALLBACK] Aliyun mirror unreachable, using Tsinghua mirror...
    set "UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple/"
    "%UV%" pip install --python .runtime\venv\Scripts\python.exe httpx playwright
    if errorlevel 1 goto :fail
)
rem Verify playwright imports; reinstall if it fails
.runtime\venv\Scripts\python -c "import playwright"
if errorlevel 1 (
    echo [NOTICE] playwright check failed, reinstalling...
    "%UV%" pip install --python .runtime\venv\Scripts\python.exe --force-reinstall playwright
    if errorlevel 1 goto :fail
)
echo [READY] Runtime installed.

:run
rem One-click login protocol (ReqManLogin://host:port): upload target follows the source,
rem so one package works for any server. NOTE: inside parenthesized blocks use delayed
rem expansion !VAR!; %%VAR%% reads the pre-block value (empty) and drops the protocol arg.
set "SERVER_ARG="
if not "%~1"=="" (
    set "ARG=%~1"
    set "HOST=!ARG:ReqManLogin://=!"
    if not "!HOST!"=="!ARG!" set "SERVER_ARG=http://!HOST!"
)
if defined SERVER_ARG (
    echo [SERVER] !SERVER_ARG!
    .runtime\venv\Scripts\python amro_login.py --server "!SERVER_ARG!"
) else (
    echo [SERVER] built-in address from package
    .runtime\venv\Scripts\python amro_login.py
)
set "LOGIN_EXIT=%errorlevel%"
if not "%LOGIN_EXIT%"=="0" (
    echo [NOT DONE] See messages above. Closing in 5 seconds...
    timeout /t 5 /nobreak >nul
    exit /b %LOGIN_EXIT%
)
echo [DONE] Login completed. Closing in 3 seconds...
timeout /t 3 /nobreak >nul
exit /b 0


:fail
echo [FAILED] Network issue? Check connection and re-run, or install runtime manually.
pause
exit /b 1
