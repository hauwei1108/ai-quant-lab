@echo off
python -B "%~dp0tools\bot\bin\bot.py" %*
exit /b %errorlevel%
