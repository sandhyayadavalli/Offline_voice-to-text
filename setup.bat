@echo off
rem One-time setup on a new machine: builds the venv and installs the packages.
rem Keep this file pure ASCII and free of "chcp" - changing the code page partway
rem through a batch file desyncs cmd's parser and mangles every line after it.
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)

echo.
echo === Voice to Text setup ===
echo.

%PY% --version
if errorlevel 1 goto nopython

echo.
echo Creating the virtual environment in venv\ ...
%PY% -m venv venv
if errorlevel 1 goto fail

echo Installing packages (downloads a few hundred MB the first time) ...
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail

echo.
echo === Done ===
echo Double-click run_gui.bat to start the app.
echo The first launch downloads the Whisper model (about 141 MB) and needs
echo internet that one time. Everything after that runs offline.
echo.
pause
exit /b 0

:nopython
echo.
echo Python was not found. Install Python 3.9 or newer from python.org and be
echo sure to tick "Add Python to PATH" during installation, then run this again.
echo.
pause
exit /b 1

:fail
echo.
echo Setup failed - see the messages above.
echo.
pause
exit /b 1
