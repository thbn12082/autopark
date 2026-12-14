@echo off
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"
call "%~dp0chay_app.cmd" --thu-xe %*
set "TRIAL_STATUS=%ERRORLEVEL%"
if not "%TRIAL_STATUS%"=="0" pause
exit /b %TRIAL_STATUS%
