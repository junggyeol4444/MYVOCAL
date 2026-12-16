@echo off
REM MYVOCAL Studio - build the Windows installer (studio\app\dist\MYVOCAL Studio Setup *.exe).
REM Downloads Python 3.11 (uv) and Node.js 22 into studio\.tools if they are missing.
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0studio\scripts\build-exe.ps1" %*
set "ERR=%ERRORLEVEL%"
echo.
pause
exit /b %ERR%
