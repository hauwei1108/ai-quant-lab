@echo off
python -B "%~dp0tools\memory\bin\memory.py" %*
exit /b %errorlevel%
