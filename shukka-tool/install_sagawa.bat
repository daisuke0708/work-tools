@echo off
cd /d "%~dp0"
where py >nul 2>nul && (py -m pip install playwright) || (python -m pip install playwright)
echo.
echo Done. Now run start.bat
pause
