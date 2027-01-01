@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "APP_PYTHON=runtimes\app_env\Scripts\python.exe"
if not exist "%APP_PYTHON%" (
    echo Application environment not found. Run install.bat first.
    goto failed
)

"%APP_PYTHON%" -c "import PyInstaller, requests, socks; from PySide6 import QtWidgets, QtMultimedia, QtSvg" || (
    echo Missing build dependencies. Run create_app_env.bat first.
    goto failed
)

"%APP_PYTHON%" "src\karaoke_app\infrastructure\build_info.py" "build\build-version.txt" || goto failed
"%APP_PYTHON%" -m PyInstaller --noconfirm --onefile --windowed ^
    --version-file "%CD%\build\windows-version.txt" ^
    --add-data "%CD%\VERSION;karaoke_app/infrastructure" ^
    --name KaraokeMaker --distpath . --specpath build ^
    --paths "%CD%\src" --hidden-import socks --hidden-import urllib3.contrib.socks --exclude-module tkinter --exclude-module _tkinter ^
    --add-data "%CD%\build\build-version.txt;karaoke_app/infrastructure" ^
    --add-data "%CD%\src\karaoke_app\infrastructure\cpu-windows-x64.json;karaoke_app/infrastructure" ^
    --add-data "%CD%\src\karaoke_app\infrastructure\portable-models.json;karaoke_app/infrastructure" ^
    --add-data "%CD%\src\karaoke_app\infrastructure\media\fw_runner.py;karaoke_app/infrastructure/media" ^
    --add-data "%CD%\src\karaoke_app\infrastructure\media\align_runner.py;karaoke_app/infrastructure/media" ^
    --add-data "%CD%\src\karaoke_app\infrastructure\media\ctc_runner.py;karaoke_app/infrastructure/media" ^
    --add-data "%CD%\src\karaoke_app\infrastructure\media\diagnostics_runner.py;karaoke_app/infrastructure/media" ^
    "src\karaoke_app\__main__.py"
if errorlevel 1 goto failed
echo Built "%CD%\KaraokeMaker.exe"
exit /b 0

:failed
echo Build failed.
pause
exit /b 1
