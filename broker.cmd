@echo off
python -B "%~dp0tools\broker\bin\broker.py" %*
exit /b %errorlevel%
