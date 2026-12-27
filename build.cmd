@echo off
rem Builds dist\Lastframe\Lastframe.exe. Close Lastframe first.
cd /d "%~dp0"
.venv\Scripts\python.exe -m PyInstaller --noconfirm --log-level WARN packaging\lastframe.spec
if errorlevel 1 (echo Build failed.) else (echo Built dist\Lastframe\Lastframe.exe)
