"""
ui/tab_config.py - Panel de configuracion
"""
from tkinter import filedialog, messagebox
from pathlib import Path
import customtkinter as ctk
import config
import file_ops

# Modelos disponibles por proveedor
MODELOS_POR_PROVEEDOR = {
    "anthropic":  ["claude-opus-4-6", "claude-sonnet-4-6", "claude-haiku-4-5-20251001"],
    "openai":     ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "gpt-4-turbo-preview"],
    "google":     ["gemini-2.5-pro", "gemini-2.0-flash", "gemini-1.5-pro", "gemini-1.5-flash"],
    "compatible": [],   # el usuario escribe libremente
}

LABEL_PROVEEDOR = {
    "anthropic":  "Anthropic (Claude)",
    "openai":     "OpenAI (ChatGPT / GPT-4o)",
    "google":     "Google (Gemini)",
    "compatible": "Compatible OpenAI (Ollama, Mistral, LM Studio...)",
}

HINT_PROVEEDOR = {
    "anthropic":  "Obtén tu clave en https://console.anthropic.com",
    "openai":     "Obtén tu clave en https://platform.openai.com/api-keys",
    "google":     "Obtén tu clave en https://aistudio.google.com/app/apikey",
    "compatible": "URL base del endpoint compatible con OpenAI (ej. http://localhost:11434/v1)",
}


class TabConfig(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, corner_radius=0, fg_color="transparent")
        self.app = app
        self._build()

    def _build(self):
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self, text="Configuracion",
                     font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=30, pady=(25, 5))

        # -- Seccion: carpeta raiz -------------------------------------------
        s1 = self._sec("Carpeta raiz de empresas", 1)
        ctk.CTkLabel(s1, text="Ruta:").grid(row=1, column=0, padx=(15, 4), pady=8, sticky="e")
        self.root_var = ctk.StringVar(value=config.get("root_folder", ""))
        ctk.CTkEntry(s1, textvariable=self.root_var, width=400,
                     state="readonly").grid(row=1, column=1, padx=4, pady=8, sticky="ew")
        ctk.CTkButton(s1, text="Examinar...", width=100,
                      command=self._elegir_root).grid(row=1, column=2, padx=(4, 15), pady=8)
        ctk.CTkLabel(s1,
                     text="La app creara la estructura Empresa/Anno/Emitidas|Recibidas dentro de esta carpeta.",
                     text_color="gray", font=ctk.CTkFont(size=10)).grid(
            row=2, column=0, columnspan=3, padx=15, pady=(0, 6), sticky="w")
        ctk.CTkLabel(s1, text="NIF/CIF empresa:").grid(row=3, column=0, padx=(15, 4), pady=(4, 10), sticky="e")
        self.nif_empresa_var = ctk.StringVar(value=config.get("nif_empresa", ""))
        ctk.CTkEntry(s1, textvariable=self.nif_empresa_var, width=160,
                     placeholder_text="Ej: B12345678").grid(row=3, column=1, padx=4, pady=(4, 10), sticky="w")
        ctk.CTkLabel(s1, text="NIF propio del receptor — se usa en el prompt de Recibidas para evitar confusiones",
                     text_color="gray", font=ctk.CTkFont(size=10)).grid(
            row=3, column=2, padx=(4, 15), pady=(4, 10), sticky="w")

        # -- Seccion: IA -----------------------------------------------------
        s2 = self._sec("Inteligencia Artificial (para facturas en imagen o PDF escaneado)", 2)
        self._s2 = s2

        # Proveedor
        ctk.CTkLabel(s2, text="Proveedor:").grid(row=1, column=0, padx=(15, 4), pady=8, sticky="e")
        prvs = list(LABEL_PROVEEDOR.values())
        prv_guardado = config.get("api_provider", "anthropic")
        self.provider_var = ctk.StringVar(value=LABEL_PROVEEDOR.get(prv_guardado, prvs[0]))
        self.provider_combo = ctk.CTkComboBox(
            s2, variable=self.provider_var, width=340,
            values=prvs, command=self._on_provider_change)
        self.provider_combo.grid(row=1, column=1, columnspan=2, padx=(4, 15), pady=8, sticky="w")

        # API Key
        ctk.CTkLabel(s2, text="API Key:").grid(row=2, column=0, padx=(15, 4), pady=8, sticky="e")
        self.api_key_var = ctk.StringVar(value=config.get("api_key", ""))
        self.api_entry = ctk.CTkEntry(s2, textvariable=self.api_key_var, width=380, show="*")
        self.api_entry.grid(row=2, column=1, padx=4, pady=8, sticky="ew")
        ctk.CTkButton(s2, text="Ver", width=50,
                      command=self._toggle_api).grid(row=2, column=2, padx=(4, 15), pady=8)

        # Base URL (solo para proveedor "compatible")
        ctk.CTkLabel(s2, text="URL base:").grid(row=3, column=0, padx=(15, 4), pady=8, sticky="e")
        self.base_url_var = ctk.StringVar(value=config.get("api_base_url", ""))
        self.base_url_entry = ctk.CTkEntry(s2, textvariable=self.base_url_var, width=380,
                                           placeholder_text="http://localhost:11434/v1")
        self.base_url_entry.grid(row=3, column=1, columnspan=2, padx=(4, 15), pady=8, sticky="ew")

        # Modelo (combo si lista conocida, entrada libre si compatible)
        ctk.CTkLabel(s2, text="Modelo:").grid(row=4, column=0, padx=(15, 4), pady=8, sticky="e")
        self.model_var = ctk.StringVar(value=config.get("api_model", "claude-opus-4-6"))
        self.model_entry = ctk.CTkEntry(s2, textvariable=self.model_var, width=280,
                                        placeholder_text="nombre-del-modelo")
        self.model_entry.grid(row=4, column=1, padx=4, pady=8, sticky="w")
        self.model_combo = ctk.CTkComboBox(s2, variable=self.model_var, width=280, values=[""])
        self.model_combo.grid(row=4, column=1, padx=4, pady=8, sticky="w")

        # Hint dinamico
        self.hint_label = ctk.CTkLabel(s2, text="", text_color="gray", font=ctk.CTkFont(size=10))
        self.hint_label.grid(row=5, column=0, columnspan=3, padx=15, pady=(0, 10), sticky="w")

        # Inicializar estado segun proveedor guardado
        self._on_provider_change(self.provider_var.get())

        # -- Seccion: apariencia --------------------------------------------
        s3 = self._sec("Apariencia", 3)
        ctk.CTkLabel(s3, text="Tema:").grid(row=1, column=0, padx=(15, 4), pady=8, sticky="e")
        self.theme_var = ctk.StringVar(value=config.get("theme", "dark"))
        ctk.CTkSegmentedButton(s3, variable=self.theme_var, values=["dark", "light", "system"],
                               command=lambda v: ctk.set_appearance_mode(v)).grid(
            row=1, column=1, padx=4, pady=8, sticky="w")

        ctk.CTkButton(self, text="Guardar configuracion",
                      font=ctk.CTkFont(size=13, weight="bold"),
                      fg_color="#2E7D32", hover_color="#1B5E20",
                      command=self._guardar).grid(row=4, column=0, padx=30, pady=(15, 8), sticky="w")

    # -- helpers -------------------------------------------------------------

    def _sec(self, titulo, row):
        f = ctk.CTkFrame(self, corner_radius=10)
        f.grid(row=row, column=0, sticky="ew", padx=20, pady=8)
        f.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(f, text=titulo,
                     font=ctk.CTkFont(size=12, weight="bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=15, pady=(12, 4))
        return f

    def _elegir_root(self):
        r = filedialog.askdirectory(title="Seleccionar carpeta raiz de empresas")
        if r:
            self.root_var.set(r)

    def _toggle_api(self):
        self.api_entry.configure(show="" if self.api_entry.cget("show") == "*" else "*")

    def _proveedor_key(self) -> str:
        label = self.provider_var.get()
        for k, v in LABEL_PROVEEDOR.items():
            if v == label:
                return k
        return "anthropic"

    def _on_provider_change(self, value=None):
        prv = self._proveedor_key()
        modelos = MODELOS_POR_PROVEEDOR.get(prv, [])
        hint = HINT_PROVEEDOR.get(prv, "")

        if prv == "compatible":
            self.base_url_entry.grid()
        else:
            self.base_url_entry.grid_remove()

        if modelos:
            self.model_combo.configure(values=modelos)
            if self.model_var.get() not in modelos:
                self.model_var.set(modelos[0])
            self.model_combo.grid()
            self.model_entry.grid_remove()
        else:
            self.model_entry.grid()
            self.model_combo.grid_remove()

        self.hint_label.configure(text=hint)

    # -- guardar -------------------------------------------------------------

    def _guardar(self):
        cfg = config.load()
        cfg.update({
            "root_folder":  self.root_var.get(),
            "api_key":      self.api_key_var.get(),
            "api_provider": self._proveedor_key(),
            "api_model":    self.model_var.get(),
            "api_base_url": self.base_url_var.get().strip(),
            "theme":        self.theme_var.get(),
            "nif_empresa":  self.nif_empresa_var.get().strip().upper(),
        })
        config.save(cfg)
        root = Path(cfg["root_folder"])
        if cfg["root_folder"] and not root.exists():
            if messagebox.askyesno("Carpeta no existe", "Crear la carpeta?\n" + str(root)):
                root.mkdir(parents=True, exist_ok=True)
        messagebox.showinfo("Guardado", "Configuracion guardada.")
        self.app._panels["procesar"].on_show()
