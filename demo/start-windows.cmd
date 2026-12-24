@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "KM_PY=py -3.12"
%KM_PY% -I -B -c "import sys;sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
if not errorlevel 1 goto ready
set "KM_PY=python"
%KM_PY% -I -B -c "import sys;sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
if not errorlevel 1 goto ready
echo Python 3.12 is required for local speech. Install it from https://www.python.org/
goto failed

:ready
%KM_PY% -I -B -X utf8 "%~dp0bootstrap.py" %*
if not errorlevel 1 exit /b 0

:failed
echo You can also open index.html in this folder for the text demo.
if "%~1"=="" pause
exit /b 1
