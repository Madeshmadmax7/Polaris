@echo off
setlocal
if "%~1"=="" (
    call "%~dp0polaris.bat" help
) else (
    call "%~dp0polaris.bat" %*
)
exit /b %errorlevel%
