@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [.venv not found] run 安装环境.bat first
    pause
    exit /b 1
)

echo Starting with console so errors stay visible. Close this window to quit.
".venv\Scripts\python.exe" "tbh_helper.py"
pause
