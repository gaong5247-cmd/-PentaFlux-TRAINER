@echo off
python "%~dp0generate.py" %*
exit /b %errorlevel%
