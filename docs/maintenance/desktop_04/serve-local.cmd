@echo off
py -3 "%~dp0serve.py"
if errorlevel 1 pause
