@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo   create private repo and push
echo ============================================
echo.

where gh >nul 2>nul
if errorlevel 1 goto NOGH

gh auth status >nul 2>nul
if errorlevel 1 goto NOLOGIN

echo Creating private repo "tbh-helper" ...
gh repo create tbh-helper --private --source=. --remote=origin --push
if errorlevel 1 (
    echo.
    echo [FAILED] repo create or push failed.
    echo If the repo already exists, try:
    echo    git remote add origin https://github.com/^<you^>/tbh-helper.git
    echo    git push -u origin master
    pause
    exit /b 1
)

echo.
echo Done. Remote:
git remote -v
pause
exit /b 0

:NOGH
echo [gh not found] GitHub CLI is not installed.
echo.
echo   A. install gh:  https://cli.github.com/
echo      then run:    gh auth login
echo      then run this file again
echo.
echo   B. or create a PRIVATE repo yourself on github.com, then:
echo        git remote add origin https://github.com/^<you^>/tbh-helper.git
echo        git push -u origin master
echo.
pause
exit /b 1

:NOLOGIN
echo [not logged in] run this first:
echo     gh auth login
pause
exit /b 1
