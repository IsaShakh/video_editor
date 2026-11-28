@echo off
setlocal
cd /d "%~dp0"
runtime\python\python.exe -X utf8 editor.py serve --library "%~dp0projects"
if errorlevel 1 pause
