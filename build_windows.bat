@echo off
rem Builds Kanzen for Windows into <dist> = %USERPROFILE%\.kanzen\dist (outside the source folder):
rem   <dist>\Kanzen\Kanzen.exe         the app (folder), with build.json for in-app updates
rem   <dist>\Kanzen-Setup-<version>.exe        an installer too, if Inno Setup 6 is installed
rem A copy installed with install_windows.ps1 (development only) sees each new build here and offers "Restart and update".
rem Needs Python 3.13 (python.org or Microsoft Store). Set KANZEN_DIST to build somewhere else.
rem Set KANZEN_RELEASE=1 for a build you'll give to other people: it leaves this computer's paths out of build.json.
rem Set KANZEN_BUILDENV to keep the build's Python environment somewhere else. Library versions come from requirements-lock.txt.
setlocal
cd /d "%~dp0"
if not defined KANZEN_DIST set "KANZEN_DIST=%USERPROFILE%\.kanzen\dist"
set "BENV=%USERPROFILE%\.kanzen\buildenv"
if defined KANZEN_BUILDENV set "BENV=%KANZEN_BUILDENV%"

if not exist "%BENV%\Scripts\python.exe" (
  echo Creating the build environment in %BENV% ...
  py -3.13 -m venv "%BENV%" 2>nul || python -m venv "%BENV%" || goto :fail
)
"%BENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-build.txt -c requirements-lock.txt || goto :fail
"%BENV%\Scripts\python.exe" packaging\make_icons.py || goto :fail
"%BENV%\Scripts\python.exe" -m PyInstaller --noconfirm --clean --distpath "%KANZEN_DIST%" --workpath "%TEMP%\kanzen-build" packaging\Kanzen.spec || goto :fail
"%BENV%\Scripts\python.exe" packaging\stamp_build.py "%KANZEN_DIST%" || goto :fail
for /f %%V in ('"%BENV%\Scripts\python.exe" packaging\stamp_build.py --version') do set "VER=%%V"

set "ISCC="
for %%I in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe") do if exist %%I set "ISCC=%%~I"
if defined ISCC (
  "%ISCC%" /Q "/DDist=%KANZEN_DIST%" "/DAppVersion=%VER%" packaging\installer.iss || goto :fail
  echo Installer: %KANZEN_DIST%\Kanzen-Setup-%VER%.exe
)
echo.
echo Done: %KANZEN_DIST%\Kanzen\Kanzen.exe  (version %VER%)
echo To install this build without the installer (development):  powershell -ExecutionPolicy Bypass -File packaging\install_windows.ps1 -Source "%KANZEN_DIST%\Kanzen"
exit /b 0
:fail
echo Build failed.
exit /b 1
