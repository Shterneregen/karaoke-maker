@echo off
setlocal
python -m pip install -r requirements.txt
pyinstaller --noconfirm --onefile --windowed --name KaraokeCloneLocal ^
  --add-data "config.json;." ^
  src\app.py
endlocal
