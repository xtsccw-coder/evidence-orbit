@echo off
setlocal
set "PYTHONUTF8=1"
python "%~dp0scripts\evidence_orbit.py" menu
exit /b %ERRORLEVEL%
