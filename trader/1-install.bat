@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist trader\app.py cd ..
set PYTHONUTF8=1
set "PATH=%PATH%;%USERPROFILE%\.local\bin;%LOCALAPPDATA%\Microsoft\WinGet\Links"
where uv >nul 2>nul || winget install --id astral-sh.uv -e
uv run --no-project --python 3.13 --with kwcli==1.0.3 python -c "import kiwoom, sys; print('OK - Python', sys.version.split()[0])"
echo.
pause
