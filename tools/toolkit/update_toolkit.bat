@echo off
chcp 65001 >nul
setlocal
set "DIR=%~dp0"
set "SERVER_URL=__SERVER_URL__"
set "NO_PROXY=*"
set "HTTP_PROXY="
set "HTTPS_PROXY="
set "ALL_PROXY="

copy /y "%DIR%update_worker.ps1" "%TEMP%\reqman_update_worker.ps1" >nul
start "ReqMan Toolkit Update" powershell -NoExit -ExecutionPolicy Bypass -File "%TEMP%\reqman_update_worker.ps1" -ProtocolUrl "%~1" -InstallDir "%DIR%." -ServerUrl "%SERVER_URL%"
exit /b 0
