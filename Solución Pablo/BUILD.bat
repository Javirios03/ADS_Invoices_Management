@echo off
echo ============================================================
echo  FacturasApp - Compilar a EXE
echo ============================================================
pyinstaller --version >nul 2>&1 || pip install pyinstaller
echo Compilando (1-3 minutos)...
pyinstaller --onefile --windowed --name "FacturasApp" --add-data "ui;ui" --hidden-import "customtkinter" --hidden-import "pdfplumber" --hidden-import "openpyxl" --hidden-import "matplotlib" --hidden-import "matplotlib.backends.backend_tkagg" --hidden-import "PIL" --hidden-import "requests" --hidden-import "sqlite3" --collect-all customtkinter --collect-all pdfplumber main.py
echo.
if exist "dist\FacturasApp.exe" (
    echo EXE generado: dist\FacturasApp.exe
    echo Copia ese archivo a cualquier PC con Windows.
) else (
    echo ERROR: No se genero el EXE.
)
pause
