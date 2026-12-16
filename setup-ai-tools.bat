@echo off
REM MYVOCAL - install all AI tools (ACE-Step, Demucs, Applio, DiffSinger, ONNX, MFA, SDXL, ffmpeg)
REM and write their paths into MYVOCAL Studio settings. Safe to run again (resumes / re-checks).
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0studio\scripts\setup-ai-tools.ps1" %*
set "ERR=%ERRORLEVEL%"
echo.
pause
exit /b %ERR%
