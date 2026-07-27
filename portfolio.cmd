@echo off
python -B "%~dp0tools\portfolio\bin\portfolio.py" %*
exit /b %errorlevel%
