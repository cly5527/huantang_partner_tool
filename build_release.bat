@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
  set "PYTHON=.venv\Scripts\python.exe"
) else (
  set "PYTHON=python"
)

"%PYTHON%" --version
if errorlevel 1 (
  echo.
  echo [ERROR] Python was not found.
  echo Install Python or create the project virtual environment first.
  echo.
  pause
  exit /b 1
)

"%PYTHON%" build_release.py
set "RESULT=%ERRORLEVEL%"

echo.
if not "%RESULT%"=="0" (
  echo [FAILED] Build failed. Read the messages above.
) else (
  echo [DONE] Release files are in the disk folder.
)
echo.
pause
exit /b %RESULT%
