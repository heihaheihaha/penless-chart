@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0start-windows.ps1" %*
set "penless_result=%errorlevel%"
if not "%penless_result%"=="0" pause
exit /b %penless_result%
