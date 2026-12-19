@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0dist\iOS极速签发助手\iOS极速签发助手.exe" (
    start "" "%~dp0dist\iOS极速签发助手\iOS极速签发助手.exe" %*
    exit /b 0
)
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app.py" %*
    exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0app.py" %*
    exit /b 0
)
if exist "%ProgramData%\miniconda3\pythonw.exe" (
    start "" "%ProgramData%\miniconda3\pythonw.exe" "%~dp0app.py" %*
    exit /b 0
)
echo 未找到可用的封装程序或 Python 环境，请先下载 Release 免安装版或运行 pip install -r requirements.txt
pause
