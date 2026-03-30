@echo off
cd /d %~dp0

title Karaoke Maker Installer

echo.
echo =========================================
echo        KARAOKE MAKER INSTALLER
echo =========================================
echo.

REM ------------------------------
REM CHECK GIT
REM ------------------------------
echo [1/6] Checking GIT...
git --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: Git is not installed
    echo Install Git: https://git-scm.com/
    pause
    exit /b 1
)
echo OK

REM ------------------------------
REM CHECK PYTHON
REM ------------------------------
echo [2/6] Checking Python 3.10...

py -3.10 -c "import sys" >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: Python 3.10 not found
    echo Install Python 3.10 and try again
    pause
    exit /b 1
)
echo OK

REM ------------------------------
REM APP ENV
REM ------------------------------
echo.
echo [3/6] Installing app environment...
call create_app_env.bat
if %errorlevel% neq 0 (
    echo ERROR during app env install
    pause
    exit /b 1
)

REM ------------------------------
REM CHECK CUDA
REM ------------------------------
echo.
echo [4/6] Checking CUDA availability...

nvidia-smi >nul 2>&1
if %errorlevel% neq 0 (
    echo CUDA not detected → skipping CUDA runtime
    set USE_CUDA=0
) else (
    echo CUDA detected
    set USE_CUDA=1
)

REM ------------------------------
REM CPU RUNTIME
REM ------------------------------
echo.
echo [5/6] Installing CPU runtime...
call create_runtime_cpu.bat

if %errorlevel% neq 0 (
    echo ERROR during CPU runtime install
    pause
    exit /b 1
)

REM ------------------------------
REM CUDA RUNTIME
REM ------------------------------
echo [6/6] Installing CUDA runtime...
if %USE_CUDA%==1 (
    call create_runtime_cuda.bat

    if %errorlevel% neq 0 (
        echo ERROR during CUDA runtime install
        pause
        exit /b 1
    )
) else (
    echo CUDA is not supported
)

REM ------------------------------
REM DONE
REM ------------------------------
echo.
echo =========================================
echo         INSTALL COMPLETED
echo =========================================
echo.
echo Run the app using: run_app.bat
echo.

pause