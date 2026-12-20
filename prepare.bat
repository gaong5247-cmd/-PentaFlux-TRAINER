@echo off
python "%~dp0prepare_rapfi.py" %*
exit /b %errorlevel%
