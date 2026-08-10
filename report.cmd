@echo off
if /I "%~1"=="alert" goto :go_alert
if /I "%~1"=="alert-receipt" goto :go_alert
python -B "%~dp0tools\report\bin\report.py" %*
exit /b %errorlevel%

:go_alert
pushd "%~dp0"
set "report_exe=%TEMP%\ai-quant-lab-report-%RANDOM%-%RANDOM%.exe"
go build -o "%report_exe%" .\cmd\report
if errorlevel 1 (
    set "go_exit=6"
    goto :go_cleanup
)
"%report_exe%" %*
set "go_exit=%errorlevel%"
:go_cleanup
del /q "%report_exe%" >nul 2>&1
popd
exit /b %go_exit%
