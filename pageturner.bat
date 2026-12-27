@echo off
rem Start PageTurner. First time: py -3.13 -m venv .venv  then  .venv\Scripts\pip install -r requirements.txt
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app.py" %*
