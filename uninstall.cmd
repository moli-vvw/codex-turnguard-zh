@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
echo Uninstall Codex Turn Guard Chinese UI / Turn Guard runtime (default isolated paths).
echo auth.json, sessions and unmanaged settings are never deleted.
echo To uninstall a custom -CodexHome / -InstallRoot or shared mode, run uninstall.ps1 with parameters instead.
choice /C YN /M "Continue with default isolated uninstall"
if errorlevel 2 exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%uninstall.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
echo Exit code: %RC%
pause
exit /b %RC%
