@echo off
python -B "%~dp0tools\ops\bin\ops.py" %*
exit /b %errorlevel%
