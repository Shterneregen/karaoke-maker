@echo off
setlocal
cd /d "%~dp0" || exit /b 1
call run_app.bat --qt
exit /b %ERRORLEVEL%
