@echo off
setlocal
set "PYTHONUTF8=1"
where python.exe >nul 2>nul
if errorlevel 1 (
  echo 未找到 Python 3。请先安装 Python 3.10 或更高版本。
  echo 下载地址：https://www.python.org/downloads/
  pause
  exit /b 1
)
python "%~dp0scripts\control_center.py"
