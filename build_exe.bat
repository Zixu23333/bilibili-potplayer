@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -m pip install -r requirements-gui.txt pyinstaller
if errorlevel 1 pause & exit /b 1
python -m PyInstaller --clean --noconfirm --onedir --windowed --name BiliLivePotPlayer --icon=app.ico --add-data "main.py;." --add-data "bilibili_potplayer_app.json;." --add-data "使用说明.md;." --add-data "app.ico;." app.py
if errorlevel 1 pause & exit /b 1
for /f "usebackq delims=" %%I in (`python -c "import sys; print(sys.base_prefix)"`) do set "PYTHON_HOME=%%I"
copy /y "%PYTHON_HOME%\DLLs\libssl-3-x64.dll" "dist\BiliLivePotPlayer\_internal\libssl-3-x64.dll" >nul
if errorlevel 1 pause & exit /b 1
copy /y "%PYTHON_HOME%\DLLs\libcrypto-3-x64.dll" "dist\BiliLivePotPlayer\_internal\libcrypto-3-x64.dll" >nul
if errorlevel 1 pause & exit /b 1
echo.
echo 打包完成：%~dp0dist\BiliLivePotPlayer\BiliLivePotPlayer.exe
pause
