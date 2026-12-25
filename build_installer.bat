@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PYTHON=E:\code\automation\.venv\Scripts\python.exe"
set "ISCC=E:\Program Files\Inno Setup 7\ISCC.exe"
set "APP_VERSION=1.0.0"

if not exist "%PYTHON%" (
    echo 找不到 Python：%PYTHON%
    pause
    exit /b 1
)

if not exist "%ISCC%" (
    echo 找不到 Inno Setup：%ISCC%
    pause
    exit /b 1
)

> version.txt echo %APP_VERSION%

"%PYTHON%" -m pip install -r requirements-gui.txt pyinstaller
if errorlevel 1 (
    echo 依赖安装失败
    pause
    exit /b 1
)

"%PYTHON%" -m PyInstaller --clean --noconfirm --onedir --windowed --name BiliLivePotPlayer --icon=app.ico --add-data "main.py;." --add-data "bilibili_potplayer_app.json;." --add-data "使用说明.md;." --add-data "app.ico;." app.py
if errorlevel 1 (
    echo PyInstaller 打包失败
    pause
    exit /b 1
)

for /f "usebackq delims=" %%I in (`"%PYTHON%" -c "import sys; print(sys.base_prefix)"`) do set "PYTHON_HOME=%%I"
copy /y "%PYTHON_HOME%\DLLs\libssl-3-x64.dll" "dist\BiliLivePotPlayer\_internal\libssl-3-x64.dll" >nul
if errorlevel 1 (
    echo 修复 Python SSL DLL 失败：libssl-3-x64.dll
    pause
    exit /b 1
)
copy /y "%PYTHON_HOME%\DLLs\libcrypto-3-x64.dll" "dist\BiliLivePotPlayer\_internal\libcrypto-3-x64.dll" >nul
if errorlevel 1 (
    echo 修复 Python SSL DLL 失败：libcrypto-3-x64.dll
    pause
    exit /b 1
)

"%ISCC%" installer.iss
if errorlevel 1 (
    echo 安装包编译失败
    pause
    exit /b 1
)

echo.
echo 安装包已生成：%~dp0dist_installer\BiliLivePotPlayer-Setup.exe
pause
