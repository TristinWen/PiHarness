@echo off
chcp 65001 >nul
title QwenHarness Llama Native UI Chat - GPU
cd /d "%~dp0"
py.exe -3.11 "%~dp0scripts\launch_llama_ui_chat.py"
if errorlevel 1 pause
