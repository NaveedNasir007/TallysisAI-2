@echo off
REM Tallysis AI Automation Framework - Daily Run Script
REM Modify the paths below if your Python installation or project folder is different.

cd /d "%~dp0"
echo Starting Tallysis AI Scraper...

REM Run the main Python script
python main.py

echo Tallysis AI Scraper finished.
pause
