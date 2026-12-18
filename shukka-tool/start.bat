@echo off
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 goto usepy
python app.py
goto end
:usepy
py app.py
:end
pause
