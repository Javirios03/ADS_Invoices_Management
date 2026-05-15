@echo off
cd /d "%~dp0"
python main.py
if %errorlevel% neq 0 (
    echo Error. Ejecuta INSTALAR.bat primero.
    pause
)
