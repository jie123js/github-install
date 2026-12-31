@echo off
chcp 65001 >nul
title GitStore - 开源一键装启动器
cd /d "%~dp0"
echo 正在启动 GitStore 开源一键装平台...
python server.py --port 8765 --open
if errorlevel 1 (
    echo.
    echo 启动失败：请确认电脑已安装 Python 3 并已加入 PATH。
    pause
)
