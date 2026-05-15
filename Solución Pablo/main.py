"""
FacturasApp v1.0 — Libro Registro AEAT (Emitidas / Recibidas)
Punto de entrada principal.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def main():
    try:
        import customtkinter
    except ImportError:
        import tkinter.messagebox as mb
        mb.showerror("Dependencia faltante",
                     "customtkinter no está instalado.\n\n"
                     "Ejecuta INSTALAR.bat o:\n  pip install customtkinter")
        return

    from ui.main_window import App
    App().mainloop()


if __name__ == "__main__":
    main()
