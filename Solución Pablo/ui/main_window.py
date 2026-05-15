"""
ui/main_window.py - Ventana principal con sidebar de navegacion
"""
import customtkinter as ctk
import config
from ui.tab_procesar  import TabProcesar
from ui.tab_historial import TabHistorial
from ui.tab_dashboard import TabDashboard
from ui.tab_config    import TabConfig
from ui.tab_memoria   import TabMemoria

NAV_ITEMS = [
    ("Procesar",       "procesar"),
    ("Historial",      "historial"),
    ("Dashboard",      "dashboard"),
    ("Memoria",        "memoria"),
    ("Configuracion",  "config"),
]
APP_VERSION = "1.1.0"


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        cfg = config.load()
        ctk.set_appearance_mode(cfg.get("theme", "dark"))
        ctk.set_default_color_theme(cfg.get("color_theme", "blue"))
        self.title("FacturasApp - Libro Registro AEAT  v" + APP_VERSION)
        self.geometry(str(cfg.get("window_width",1200)) + "x" + str(cfg.get("window_height",750)))
        self.minsize(900, 600)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build_layout()
        self._nav("procesar")

    def _build_layout(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, width=200, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_rowconfigure(len(NAV_ITEMS) + 2, weight=1)

        ctk.CTkLabel(self.sidebar, text="FacturasApp",
                     font=ctk.CTkFont(size=16, weight="bold")).grid(
            row=0, column=0, padx=15, pady=(20,4))
        ctk.CTkLabel(self.sidebar, text="v" + APP_VERSION,
                     font=ctk.CTkFont(size=10), text_color="gray").grid(
            row=1, column=0, padx=15, pady=(0,10))
        ctk.CTkFrame(self.sidebar, height=1, fg_color="gray40").grid(
            row=2, column=0, sticky="ew", padx=10, pady=(0,10))

        self._nav_buttons = {}
        for idx, (label, key) in enumerate(NAV_ITEMS):
            btn = ctk.CTkButton(
                self.sidebar, text=label, anchor="w", corner_radius=8, height=40,
                fg_color="transparent", hover_color=("gray80","gray30"),
                command=lambda k=key: self._nav(k))
            btn.grid(row=idx+3, column=0, padx=10, pady=4, sticky="ew")
            self._nav_buttons[key] = btn

        self.content = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self._panels = {
            "procesar":  TabProcesar(self.content, self),
            "historial": TabHistorial(self.content, self),
            "dashboard": TabDashboard(self.content, self),
            "memoria":   TabMemoria(self.content, self),
            "config":    TabConfig(self.content, self),
        }
        for panel in self._panels.values():
            panel.grid(row=0, column=0, sticky="nsew")

    def _nav(self, key):
        for k, btn in self._nav_buttons.items():
            btn.configure(fg_color=("gray75","gray25") if k == key else "transparent")
        for k, panel in self._panels.items():
            if k == key:
                panel.tkraise()
                if hasattr(panel, "on_show"):
                    panel.on_show()

    def refresh_dashboard(self):
        if "dashboard" in self._panels:
            self._panels["dashboard"].refresh()

    def refresh_historial(self):
        if "historial" in self._panels:
            self._panels["historial"].refresh()

    def refresh_memoria(self):
        if "memoria" in self._panels:
            self._panels["memoria"].on_show()

    def _on_close(self):
        cfg = config.load()
        cfg["window_width"]  = self.winfo_width()
        cfg["window_height"] = self.winfo_height()
        config.save(cfg)
        self.destroy()
