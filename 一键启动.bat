@echo off
cd /d "%~dp0"
title AI-Zhang one-click start

echo.
echo  Starting AI-Zhang (backend + fixed tunnel)...
echo  Public URL: https://chat.example.com/
echo  Keep this window open while chatting.
echo  Ctrl+C = stop chat, keep Chinese offline page.
echo.

if not exist "%~dp0start.ps1" (
  echo [ERROR] start.ps1 not found
  goto :end
)

powershell -NoProfile -ExecutionPolicy Bypass -NoLogo -File "%~dp0start.ps1"
set EXITCODE=%ERRORLEVEL%

echo.
if not "%EXITCODE%"=="0" (
  echo Start failed. Exit code %EXITCODE%.
  echo See logs\start-last.txt and logs\tunnel.err.log
) else (
  echo Chat service stopped. Offline park may still be running.
  echo Fully stop: double-click the full-stop bat in this folder.
)

:end
echo.
pause
exit /b %EXITCODE%