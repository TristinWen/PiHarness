@echo off
echo Optional archive launcher. Normal start.bat keeps all sessions.
echo Use a shortcut to scripts\launch_with_cleanup.py to archive unpinned sessions older than 30 days before launching.
echo Previewing candidates only...
call "%~dp0clean_sessions_auto.bat"
