@echo off
rem Runs Kanzen from source (for development), with the library versions in requirements-lock.txt. Needs Python 3.13.
rem For the normal app, use the installer from the Releases page, or build it with build_windows.bat.
cd /d "%~dp0"
set "ENV=%USERPROFILE%\.kanzen\env"
if not exist "%ENV%\Scripts\python.exe" (
  echo First run: creating a Python environment in %ENV% ^(one time, ~1 minute^)...
  py -3.13 -m venv "%ENV%" 2>nul || python -m venv "%ENV%"
)
"%ENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt -c requirements-lock.txt || (
  echo Setup failed. Check your internet connection and run this again.
  pause
  exit /b 1
)
start "" "%ENV%\Scripts\pythonw.exe" Kanzen.pyw %*
