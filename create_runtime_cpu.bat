@echo off
cd /d %~dp0

echo ================================
echo Creating CPU runtime
echo ================================

py -3.10 -m venv runtimes\cpu

call runtimes\cpu\Scripts\activate

echo Updating pip...
python -m pip install --upgrade pip setuptools wheel

echo Installing PyTorch CPU...
python -m pip install torch==2.1.2 torchvision==0.16.2 torchaudio==2.1.2

echo Installing ML dependencies...
python -m pip install -r requirements_ml.txt -r requirements_instrumental.txt
if errorlevel 1 exit /b 1

echo ================================
echo CPU runtime READY
echo ================================

pause
