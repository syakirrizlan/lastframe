@echo off
rem Starts Lastframe from source, without a terminal window
set "PYTHONPATH=%~dp0src"
start "" "%~dp0.venv\Scripts\pythonw.exe" -m lastframe %*
