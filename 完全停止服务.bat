@echo off
cd /d "%~dp0"
title Stop AI-Zhang completely
echo.
echo  Fully stop backend / tunnel / offline park ...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -NoLogo -File "%~dp0tools\stop-all.ps1"
echo.
pause
exit /b 0
