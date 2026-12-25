@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -c "import PySide6, qrcode, requests, aiohttp, brotli" >nul 2>nul
if errorlevel 1 (
    echo 正在安装 GUI 依赖，请稍等...
    python -m pip install -r requirements-gui.txt
    if errorlevel 1 (
        echo 依赖安装失败，请检查 Python/pip/网络。
        pause
        exit /b 1
    )
)
python app.py
if errorlevel 1 pause
