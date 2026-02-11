#!/bin/bash
cd "$(dirname "$0")"

# Check if Python3 is installed
if ! command -v python3 &> /dev/null; then
    echo "Python3 is not installed."
    echo "Please install Python3."
    echo "Downloads: https://www.python.org/downloads/"
    echo "Linux (Debian/Ubuntu): sudo apt update && sudo apt install python3 python3-venv python3-pip"
    echo "macOS: brew install python3"
    exit 1
fi

# Check if pip3 is installed
if ! python3 -m pip --version &> /dev/null; then
    echo "pip is not installed."
    echo "Please install python3-pip."
    exit 1
fi

echo "Python3 and pip found."

# Create venv if not exists
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
    if [ $? -ne 0 ]; then
        echo "Error creating venv."
        exit 1
    fi
else
    echo "venv already exists."
fi

# Activate venv and install dependencies
echo "Activating venv and installing dependencies..."
if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
    python3 -m pip install --upgrade pip
    python3 -m pip install -r requirements.txt
    if [ $? -ne 0 ]; then
        echo "Error installing dependencies."
        exit 1
    fi
    echo "Installation completed successfully."
else
    echo "Could not find venv activation script."
    exit 1
fi
