@echo off
rem Makes dist\CropClap\CropClap.exe. Start CropClap.cmd once before this.
cd /d "%~dp0.."
set "PY=%LOCALAPPDATA%\CropClap\venv\Scripts\python.exe"
"%PY%" -m pip install --disable-pip-version-check pyinstaller || goto fail
"%PY%" -m PyInstaller --noconfirm --distpath dist --workpath "%TEMP%\cropclap-build" scripts\CropClap.spec || goto fail
echo.
echo   Done: dist\CropClap\CropClap.exe
pause
exit /b 0
:fail
pause
exit /b 1
