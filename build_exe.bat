@echo off
cd /d "%~dp0"
py -m pip install -r requirements.txt pyinstaller
if errorlevel 1 pause & exit /b 1
py -m PyInstaller --noconfirm --clean --windowed --name SetSmith --collect-all tkinterdnd2 setsmith.py
if errorlevel 1 pause & exit /b 1
echo.
echo Build complete: dist\SetSmith\SetSmith.exe
pause
