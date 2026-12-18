@echo off
:: Portable launcher - no installation required
:: Just run this file after extracting the ZIP

setlocal
cd /d "%~dp0"

:: Set App ID for proper Windows taskbar grouping
setx APPDATA_BATCHVIDEOSTUDIO "%~dp0" >nul 2>&1

echo Starting Batch Video Studio...
start "" "%~dp0BatchVideoStudio\BatchVideoStudio.exe"

timeout /t 3 /nobreak >nul
