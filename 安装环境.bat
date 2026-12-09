@echo off
chcp 65001 >nul
title TBH小助手 - 安装环境
cd /d "%~dp0"

echo ============================================
echo   TBH Assistant - setup virtual environment
echo ============================================
echo.

if exist ".venv\Scripts\python.exe" goto REUSE

echo [1/3] creating .venv ...
where py >nul 2>nul
if errorlevel 1 goto MAKEPY
py -3.12 -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" goto MADE
py -3.11 -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" goto MADE
py -3 -m venv .venv 2>nul
goto MADE
:MAKEPY
python -m venv .venv
:MADE
if not exist ".venv\Scripts\python.exe" goto NOVENV
goto INSTALL

:REUSE
echo [1/3] .venv already exists, reuse it.

:INSTALL
echo [2/3] upgrading pip ...
".venv\Scripts\python.exe" -m pip install --upgrade pip

echo [3/3] installing requirements ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt

if not exist "assets\templates" mkdir "assets\templates"

echo.
".venv\Scripts\python.exe" -c "import sys,numpy,PIL,tkinter,customtkinter;print('python',sys.version.split()[0]);print('numpy',numpy.__version__);print('pillow',PIL.__version__);print('tkinter ok');print('customtkinter',customtkinter.__version__)"
echo.
echo Done. Now run 启动.bat
pause
exit /b 0

:NOVENV
echo.
echo [FAILED] could not create .venv
echo Please install Python 3.10+ and make sure "python" or "py" works in cmd.
pause
exit /b 1
