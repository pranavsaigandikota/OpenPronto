@echo off
rem Start Pronto with a console window that shows its log and any error.
cd /d "%~dp0.."
set PYTHONNOUSERSITE=1
".venv\Scripts\python.exe" main.py %*
pause
