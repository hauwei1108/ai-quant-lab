@echo off
python -B "%~dp0tools\strategy\bin\strategy.py" %*
exit /b %errorlevel%
