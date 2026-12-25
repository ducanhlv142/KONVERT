@echo off
rem Starts KONVERT on this computer, without Docker, and opens the browser.
rem Close the window to stop it.
chcp 65001 >nul
title KONVERT
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -m apps.local
if errorlevel 1 pause
exit /b

:nopython
echo Chưa có thư viện Python. Mở PowerShell trong thư mục này rồi chạy: uv sync
pause
exit /b 1
