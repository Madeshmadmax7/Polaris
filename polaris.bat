@echo off
setlocal
cd /d "%~dp0"

set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    where py >nul 2>nul && set "PY=py -3"
)
if not defined PY (
    echo [ERROR] Python 3.10+ was not found on PATH.
    echo Please install Python from https://www.python.org/downloads/ ^(check "Add Python to PATH"^).
    pause
    exit /b 1
)

if "%~1"=="" (
    %PY% polaris.py menu
    set "EXIT_CODE=%errorlevel%"
    if not "%EXIT_CODE%"=="0" pause
    exit /b %EXIT_CODE%
) else (
    %PY% polaris.py %*
    exit /b %errorlevel%
)
