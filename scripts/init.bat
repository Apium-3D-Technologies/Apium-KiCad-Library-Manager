@echo off
setlocal

REM Change to script directory to ensure venv and requirements.txt are found/created in the right place
cd /d "%~dp0"

REM Check if Python is installed
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo Python is not installed or not found in PATH.
    echo Please install Python from: https://www.python.org/downloads/
    echo Important: Select "Add Python to PATH" during installation.
    pause
    exit /b 1
)

REM Check if pip is installed
python -m pip --version >nul 2>&1
if %errorlevel% neq 0 (
    echo pip is not installed.
    echo Please ensure pip is installed with Python.
    pause
    exit /b 1
)

echo Python and pip found.

REM Create venv if not exists
if not exist "venv" (
    echo Creating virtual environment...
    python -m venv venv
    if %errorlevel% neq 0 (
        echo Error creating venv.
        pause
        exit /b 1
    )
) else (
    echo venv already exists.
)

REM Activate venv and install dependencies
echo Activating venv and installing dependencies...
if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
    pip install -r requirements.txt
    if errorlevel 1 (
        echo Error installing dependencies.
        pause
        exit /b 1
    )
    echo Installation completed successfully.
) else (
    echo Could not find venv activation script.
    pause
    exit /b 1
)

pause
