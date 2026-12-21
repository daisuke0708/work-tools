@echo off
chcp 65001 >nul
rem work-tools manual update
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update-tools.ps1" %*
echo.
pause
