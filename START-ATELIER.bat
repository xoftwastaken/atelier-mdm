@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    python infra\team_local.py start %*
) else (
    py -3 infra\team_local.py start %*
)
set "ATELIER_EXIT=%ERRORLEVEL%"
pause
exit /b %ATELIER_EXIT%
