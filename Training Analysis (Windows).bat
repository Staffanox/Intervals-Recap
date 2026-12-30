@echo off
rem Double-click to create your training analysis (Windows).
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 intervals_training.py %*
  goto done
)
where python >nul 2>nul
if %errorlevel%==0 (
  python intervals_training.py %*
  goto done
)
echo.
echo Python 3 is not installed.
echo Opening python.org - install it, tick "Add python.exe to PATH", then double-click this file again.
start "" https://www.python.org/downloads/
:done
echo.
pause
