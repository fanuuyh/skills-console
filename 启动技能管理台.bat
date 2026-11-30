@echo off
rem 兼容旧快捷方式与旧路径；实际入口是同目录的 start.bat。
call "%~dp0start.bat" %*
exit /b %ERRORLEVEL%
