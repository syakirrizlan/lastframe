@echo off
rem Builds dist\Lastframe\Lastframe.exe. Close Lastframe first.
rem Work files go to the temp folder: they include an unfinished Lastframe.exe that cannot start.
cd /d "%~dp0"
.venv\Scripts\python.exe -m PyInstaller --noconfirm --log-level WARN --workpath "%TEMP%\lastframe-build" %* packaging\lastframe.spec
if errorlevel 1 (echo Build failed.) else (echo Built dist\Lastframe\Lastframe.exe)
