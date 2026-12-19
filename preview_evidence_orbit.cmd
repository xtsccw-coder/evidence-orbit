@echo off
setlocal
set "PYTHONUTF8=1"
python "%~dp0scripts\open_portal.py" --serve
exit /b %ERRORLEVEL%
