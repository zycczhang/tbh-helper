@echo off
chcp 65001 >nul
title TBH小助手
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo [环境未安装] 请先双击运行  安装环境.bat
    echo.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -c "import numpy, PIL, customtkinter" >nul 2>nul
if errorlevel 1 (
    echo [依赖缺失] 缺少 numpy / Pillow / customtkinter, 请先双击运行  安装环境.bat
    echo.
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" "tbh_helper.py"
exit /b 0
