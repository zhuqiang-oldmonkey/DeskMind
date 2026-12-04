@echo off
setlocal
chcp 65001 >nul

set "PROJECT_DIR=%~dp0"
if "%PROJECT_DIR:~-1%"=="\" set "PROJECT_DIR=%PROJECT_DIR:~0,-1%"

set "VENV_PYTHONW=%PROJECT_DIR%\.venv\Scripts\pythonw.exe"
set "VENV_PYTHON=%PROJECT_DIR%\.venv\Scripts\python.exe"
set "SRC_DIR=%PROJECT_DIR%\src"

if defined PYTHONPATH (
    set "PYTHONPATH=%SRC_DIR%;%PYTHONPATH%"
) else (
    set "PYTHONPATH=%SRC_DIR%"
)

if exist "%VENV_PYTHONW%" goto :launch

echo [DeskMind] 未检测到虚拟环境 .venv，正在自动初始化环境并安装依赖...
where uv >nul 2>nul
if %errorlevel%==0 (
    uv venv --python 3.12 "%PROJECT_DIR%\.venv"
    if not %errorlevel%==0 goto :init_failed
    uv pip install --python "%VENV_PYTHON%" -r "%PROJECT_DIR%\requirements.txt"
    if not %errorlevel%==0 goto :init_failed
) else (
    python -m venv "%PROJECT_DIR%\.venv"
    if not %errorlevel%==0 goto :init_failed
    "%VENV_PYTHON%" -m pip install -r "%PROJECT_DIR%\requirements.txt"
    if not %errorlevel%==0 goto :init_failed
)

if not exist "%VENV_PYTHONW%" goto :init_failed

:launch
start "" /D "%PROJECT_DIR%" "%VENV_PYTHONW%" -m deskmind.main %*
exit /b 0

:init_failed
echo.
echo [DeskMind] 环境初始化或依赖安装失败，请检查 Python 3.12 与网络连接后重试。
pause
exit /b 1
