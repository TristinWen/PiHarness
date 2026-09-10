@echo off
title qwenharness one-click deployment
setlocal EnableExtensions
cd /d "%~dp0"
call "%~dp0deploy.cmd" %*
exit /b %errorlevel%
