@echo off
setlocal
cd /d "%~dp0" || exit /b 1
call build_exe.bat
if errorlevel 1 exit /b 1
"runtimes\app_env\Scripts\python.exe" -c "from zipfile import ZipFile, ZIP_DEFLATED; z = ZipFile('build/KaraokeMaker-Portable.zip', 'w', ZIP_DEFLATED); z.write('KaraokeMaker.exe', 'KaraokeMaker/KaraokeMaker.exe'); z.writestr('KaraokeMaker/portable.json', '{ }'); z.close()"
if errorlevel 1 exit /b 1
set /p APP_VERSION=<VERSION
copy /y "build\KaraokeMaker-Portable.zip" "build\KaraokeMaker-%APP_VERSION%-Portable.zip" >nul || exit /b 1
echo Built build\KaraokeMaker-Portable.zip
