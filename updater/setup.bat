@echo off
chcp 65001 >nul
rem work-tools updater setup (run once)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
echo.
pause
