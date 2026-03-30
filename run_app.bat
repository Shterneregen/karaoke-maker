@echo off
cd /d %~dp0

echo ================================
echo Starting Karaoke App
echo ================================

call app_env\Scripts\activate

python src\karaoke_app\app.py

pause