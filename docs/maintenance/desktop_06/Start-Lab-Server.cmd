@echo off
"%~dp0LocalCatalog.exe" --catalog "%~dp0catalog"
if errorlevel 1 pause
