@echo off
chcp 65001 >nul
rem work-tools 手動更新（通常は自動更新が動くので不要。すぐ更新したいとき用）
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update-tools.ps1" %*
echo.
pause
