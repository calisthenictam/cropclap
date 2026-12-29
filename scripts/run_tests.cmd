@echo off
cd /d "%~dp0.."
set "PY=%LOCALAPPDATA%\CropClap\venv\Scripts\python.exe"
"%PY%" -m pip install --disable-pip-version-check -q pytest
"%PY%" -m pytest -q tests
pause
