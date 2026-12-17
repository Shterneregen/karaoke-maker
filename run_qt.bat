@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHON=runtimes\app_env\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo Run create_app_env.bat first.
    pause
    exit /b 1
)
"%PYTHON%" -c "import PySide6" || (
    echo Update the app environment with create_app_env.bat.
    pause
    exit /b 1
)
"%PYTHON%" src\karaoke_app\__main__.py --qt
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
