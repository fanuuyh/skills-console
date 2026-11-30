@echo off
setlocal
set "SKILLS_CONSOLE_DIR=%~dp0"

set "SKILLS_CONSOLE_PYTHON=python"
where.exe /q python
if errorlevel 1 set "SKILLS_CONSOLE_PYTHON=py"
where.exe /q %SKILLS_CONSOLE_PYTHON%
if errorlevel 1 goto missing_python

%SKILLS_CONSOLE_PYTHON% -X utf8 "%SKILLS_CONSOLE_DIR%server.py" %*
set "SKILLS_CONSOLE_EXIT=%ERRORLEVEL%"
if not "%SKILLS_CONSOLE_EXIT%"=="0" pause
exit /b %SKILLS_CONSOLE_EXIT%

:missing_python
echo Skills Console needs Python 3.8+ on PATH. https://www.python.org/downloads/
pause
exit /b 1
