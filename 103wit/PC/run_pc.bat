@echo off
setlocal
set "VQF_PYTHON=C:\Users\Administrator\miniconda3\envs\gemini_yolo\python.exe"
if not exist "%VQF_PYTHON%" set "VQF_PYTHON=python"
cd /d "%~dp0"
"%VQF_PYTHON%" pc_vqf_module.py
if errorlevel 1 pause
endlocal
