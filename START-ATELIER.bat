@echo off
setlocal
cd /d "%~dp0"
if errorlevel 1 goto location_error
py -3 -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul
if not errorlevel 1 goto run_py
python -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul
if not errorlevel 1 goto run_python
echo Python 3.8 or newer is required. Install Python and run START-ATELIER.bat again.
pause
exit /b 1

:location_error
echo Could not open the Atelier project folder.
pause
exit /b 1

:run_py
py -3 infra\team_local.py start --open %*
goto finish

:run_python
python infra\team_local.py start --open %*

:finish
set "ATELIER_EXIT=%ERRORLEVEL%"
pause
exit /b %ATELIER_EXIT%
