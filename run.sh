#!/bin/bash
# One-click launcher: creates a virtual environment on first run.
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR" || exit 1

if [ ! -d venv ]; then
    python3 -m venv venv || { echo "Failed to create venv"; exit 1; }
    source venv/bin/activate
    pip install --upgrade pip
    pip install -r requirements.txt || { echo "Dependency install failed"; exit 1; }
else
    source venv/bin/activate
fi

if [ ! -f config.ini ] && [ -f config.example.ini ]; then
    cp config.example.ini config.ini
    echo "Created config.ini from config.example.ini - edit it or use Settings in the app."
fi

exec python3 main.py "${@:-app}"
