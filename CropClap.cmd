@echo off
setlocal
cd /d "%~dp0"
title CropClap
set "VENV=%LOCALAPPDATA%\CropClap\venv"
if exist "%VENV%\ready.txt" goto start
echo.
echo   First start: CropClap installs what it needs (about 250 MB).
echo   This takes a few minutes and needs internet. Later starts are quick.
echo.
set "PY="
py -3.12 -c "import sys" >nul 2>nul && set "PY=py -3.12"
if not defined PY python -c "import sys,struct; sys.exit(not ((3,10)<=sys.version_info[:2]<=(3,13) and struct.calcsize('P')==8))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython
%PY% -m venv "%VENV%" || goto fail
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto fail
"%VENV%\Scripts\python.exe" -c "import cv2, mediapipe, serial, PySide6.QtWidgets" || goto fail
set "APPDIR=%CD%"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\CropClap.lnk'); $s.TargetPath=$env:VENV+'\Scripts\pythonw.exe'; $s.Arguments=[char]34+$env:APPDIR+'\main.py'+[char]34; $s.WorkingDirectory=$env:APPDIR; $s.IconLocation=$env:APPDIR+'\assets\cropclap.ico'; $s.Save()" || echo   The desktop shortcut could not be made. Use this file to start.
echo ok> "%VENV%\ready.txt"
:start
start "" "%VENV%\Scripts\pythonw.exe" "%CD%\main.py"
exit /b 0
:nopython
echo   64-bit Python 3.12 was not found. Install it from python.org and start this file again.
pause
exit /b 1
:fail
echo.
echo   Something went wrong. The message above says what. Nothing on your computer was changed
echo   except the folder %VENV%
pause
exit /b 1
