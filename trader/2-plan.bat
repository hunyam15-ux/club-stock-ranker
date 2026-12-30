@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist trader\app.py cd ..
set PYTHONUTF8=1
set "PATH=%PATH%;%USERPROFILE%\.local\bin;%LOCALAPPDATA%\Microsoft\WinGet\Links"
where uv >nul 2>nul || (echo Run 1-install.bat first. & pause & exit /b 1)
uv run --no-project --python 3.13 --with kwcli==1.0.3 python -m trader plan --cash 10000000
echo.
pause
