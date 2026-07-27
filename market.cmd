@echo off
python -B "%~dp0tools\market\bin\market.py" %*
exit /b %errorlevel%
