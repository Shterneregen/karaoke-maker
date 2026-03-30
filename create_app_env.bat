@echo off
cd /d %~dp0

echo ================================
echo Creating APP ENV (Python 3.10)
echo ================================

py -3.10 -m venv runtimes\app_env

call runtimes\app_env\Scripts\activate

echo Updating pip...
python -m pip install --upgrade pip setuptools wheel

echo Installing app dependencies...
python -m pip install -r requirements_app.txt

echo ================================
echo APP ENV READY
echo ================================

pause