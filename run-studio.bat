@echo off
REM MYVOCAL Studio - run from this source folder (no install needed).
REM First run downloads Python 3.11 (uv) and Node.js 22 into studio\.tools.
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0studio\scripts\run-studio.ps1" %*
set "ERR=%ERRORLEVEL%"
if not "%ERR%"=="0" (
  echo.
  pause
)
exit /b %ERR%
