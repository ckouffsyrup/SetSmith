@echo off
cd /d "%~dp0"
py -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Could not install SetSmith requirements.
    pause
    exit /b 1
)
py setsmith.py
if errorlevel 1 pause
