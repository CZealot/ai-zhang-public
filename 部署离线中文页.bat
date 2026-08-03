@echo off
cd /d "%~dp0"
title Deploy AI-Zhang offline Chinese page
echo.
echo  Deploy Cloudflare Worker for offline Chinese page
echo  (one-time login in browser may be required)
echo.
powershell -NoProfile -ExecutionPolicy Bypass -NoLogo -File "%~dp0tools\deploy-offline-worker.ps1"
exit /b %ERRORLEVEL%
