@echo off
setlocal
cd /d "%~dp0"
echo === Persian Live Dubber - install ===

set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY goto nopython

rem A half-created or corrupted .venv (broken pip) is deleted and rebuilt.
if exist .venv\Scripts\python.exe .venv\Scripts\python.exe -m pip --version >nul 2>&1 || rmdir /s /q .venv
if not exist .venv\Scripts\python.exe %PY% -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail

if exist .env goto done
echo.
set "KEY="
set /p KEY=Paste your Gemini API key (Enter to skip): 
if "%KEY%"=="" goto copyenv
>.env echo GEMINI_API_KEY=%KEY%
goto done
:copyenv
copy .env.example .env >nul
echo Edit .env and put your key there.

:done
echo.
echo Install finished.
echo   Window:   start_gui.bat
echo   Console:  run.bat   (list devices: devices.bat)
pause
exit /b 0

:nopython
echo Python 3.10+ not found. Install it from https://www.python.org/downloads/ (tick "Add to PATH") and re-run.
pause
exit /b 1

:fail
echo Install failed - see the messages above.
pause
exit /b 1
