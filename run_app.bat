@echo off
setlocal
cd /d "%~dp0" || exit /b 1

echo ================================
echo Starting KaraokeMaker
echo ================================

set "APP_PYTHON=runtimes\app_env\Scripts\python.exe"
if not exist "%APP_PYTHON%" (
    echo Application environment not found. Run install.bat first.
    pause
    exit /b 1
)

if not "%~1"=="--classic" (
    "%APP_PYTHON%" -c "from PySide6 import QtWidgets, QtMultimedia, QtSvg" || (
        echo Update the app environment with create_app_env.bat or use run_app.bat --classic.
        pause
        exit /b 1
    )
)
"%APP_PYTHON%" "src\karaoke_app\__main__.py" %*
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
