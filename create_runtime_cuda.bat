@echo off
cd /d %~dp0

echo ================================
echo Creating CUDA runtime
echo ================================

py -3.10 -m venv runtimes\cuda

call runtimes\cuda\Scripts\activate

echo Updating pip...
python -m pip install --upgrade pip setuptools wheel

echo Installing PyTorch CUDA (cu121)...
python -m pip install torch==2.1.2 torchvision==0.16.2 torchaudio==2.1.2 --index-url https://download.pytorch.org/whl/cu121

echo Installing ML dependencies...
python -m pip install -r requirements_ml.txt

echo ================================
echo CUDA runtime READY
echo ================================

pause