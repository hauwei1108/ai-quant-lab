@echo off
python -B "%~dp0tools\report\bin\report.py" %*
exit /b %errorlevel%
