@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>&1
if %errorlevel% neq 0 (
  echo [错误] 未检测到 Python，请先安装 Python 3.9+。
  pause
  exit /b 1
)

python -c "import webview, PyInstaller" >nul 2>&1
if %errorlevel% neq 0 (
  echo [1/3] 正在安装桌面打包依赖 (pywebview / pyinstaller)...
  python -m pip install -r requirements-desktop.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  if %errorlevel% neq 0 (
    python -m pip install -r requirements-desktop.txt
    if %errorlevel% neq 0 (
      echo [错误] 依赖安装失败，请检查网络。
      pause
      exit /b 1
    )
  )
)

if not exist "assets\gitstore.ico" (
  echo [2/3] 正在生成应用图标...
  python scripts\make_icon.py
)

echo [3/3] 正在使用 PyInstaller 打包 GitStore.exe ...
python -m PyInstaller --noconfirm --clean gitstore.spec
if %errorlevel% neq 0 (
  echo [错误] 打包失败，请查看上方日志。
  pause
  exit /b 1
)

echo.
echo [完成] 打包成功！输出文件：dist\GitStore\GitStore.exe
echo        可直接将 dist\GitStore 整个文件夹分发给他人双击运行（无需安装 Python）。
echo.
pause
