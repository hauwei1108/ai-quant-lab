@echo off
python -B "%~dp0tools\backtest\bin\backtest.py" %*
exit /b %errorlevel%
