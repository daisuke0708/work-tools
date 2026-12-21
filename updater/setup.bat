@echo off
chcp 65001 >nul
rem work-tools 自動更新 初回セットアップ（1回だけ実行）
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
echo.
pause
