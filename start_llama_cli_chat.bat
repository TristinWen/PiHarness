@echo off
chcp 65001 >nul
title QwenHarness Llama CLI Chat - GPU
cd /d "%~dp0"
py.exe -3.11 "%~dp0scripts\launch_llama_cli_chat.py"
if errorlevel 1 pause
