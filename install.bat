@echo off
cd /d "%~dp0"
if not exist venv py -3.12 -m venv venv || py -3 -m venv venv || goto fail
venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail
venv\Scripts\python.exe download_model.py || goto fail
echo.
echo Done. Double-click run.bat to start.
pause
exit /b 0
:fail
echo.
echo Install failed. Check Python 3.11+ and your internet connection, then run install.bat again.
pause
exit /b 1
