@echo off
echo ============================================================
echo  FacturasApp - Instalacion de dependencias
echo ============================================================
echo.
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: Python no encontrado.
    echo Instala Python 3.10+ desde https://www.python.org/downloads/
    echo Marca "Add Python to PATH" durante la instalacion.
    pause & exit /b 1
)
echo Python encontrado. Instalando dependencias...
pip install customtkinter pdfplumber openpyxl matplotlib Pillow requests pyinstaller cryptography fpdf2
echo.
echo Instalacion completada.
echo  - Ejecutar la app: EJECUTAR.bat
echo  - Compilar a EXE:  BUILD.bat
pause
