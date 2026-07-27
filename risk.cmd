@echo off
python -B "%~dp0tools\risk\bin\risk.py" %*
exit /b %errorlevel%
