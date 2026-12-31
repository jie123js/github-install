@echo off
chcp 65001 >nul
where pythonw >nul 2>&1
if %errorlevel%==0 (
  start "" pythonw "%~dp0desktop.py"
  exit /b 0
)
where python >nul 2>&1
if %errorlevel%==0 (
  python "%~dp0desktop.py"
  exit /b %errorlevel%
)
echo [错误] 未检测到 Python，请先安装 Python 3.9+ 或直接运行打包好的 GitStore.exe。
pause
exit /b 1
