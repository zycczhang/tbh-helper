@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo [.venv not found] run 安装环境.bat first
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" "tbh_helper.py"
