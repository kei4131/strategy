@echo off
setlocal
chcp 65001 >nul
set "PROJECT=%~dp0project"
set "PYTHON=%PROJECT%\.venv\Scripts\python.exe"
if not exist "%PROJECT%\dashboard.py" (
    echo 找不到项目入口 "%PROJECT%\dashboard.py"
    echo 请将启动器留在包含 project 文件夹的仓库根目录。
    pause
    exit /b 1
)
if not exist "%PYTHON%" (
    echo 找不到项目解释器 "%PYTHON%"
    echo 请按 README 说明在仓库里创建虚拟环境并安装依赖。
    pause
    exit /b 1
)
pushd "%PROJECT%"
if errorlevel 1 (
    echo 无法进入项目目录 "%PROJECT%"
    pause
    exit /b 1
)
set "HEADLESS=false"
if /I "%~1"=="--headless" set "HEADLESS=true"
echo 正在启动研究台 ^| http://127.0.0.1:8501
"%PYTHON%" -B -m streamlit run "%PROJECT%\dashboard.py" --server.address=127.0.0.1 --server.port=8501 --server.headless=%HEADLESS% --server.showEmailPrompt=false
set "RESULT=%ERRORLEVEL%"
popd
if not "%RESULT%"=="0" (
    echo.
    echo 启动退出，返回码 %RESULT%。请查看上方的错误信息。
    pause
)
exit /b %RESULT%
