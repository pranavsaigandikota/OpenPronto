@echo off
title OpenPronto Installer
echo.
echo   OpenPronto - One-Click Windows Setup
echo   ===================================
echo   This will install Ollama, Python 3.11, Pronto's dependencies,
echo   create a Desktop shortcut, and launch Pronto.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_openpronto.ps1"
if errorlevel 1 (
    echo.
    echo   Setup hit an error. See the message above.
    pause
    exit /b 1
)
exit /b 0
