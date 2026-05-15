"""
ui/tab_procesar.py - Panel de procesamiento de facturas
"""
import copy
import json
import threading
import unicodedata
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
import customtkinter as ctk

import config
import database
import extractor
import excel_aeat
import file_ops
import memoria as mem
import validators

try:
    from fpdf import FPDF as _FPDF
    HAS_FPDF = True
except ImportError:
    HAS_FPDF = False

try:
    from PIL import Image as _PILImage
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


# Extensiones que SIEMPRE requieren IA
_EXT_IMG = {".jpg", ".jpeg", ".png", ".webp"}


def _safe_str(s):
    """Convierte texto a ASCII seguro para PDF (quita tildes, etc.)."""
    return unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode("ascii")


def _pedir_api_key(parent) -> str:
    """
    Muestra un dialogo modal pidiendo la API key.
    Devuelve la clave introducida o "" si el usuario cancela.
    """
    dlg = ctk.CTkToplevel(parent)
    dlg.title("API Key requerida")
    dlg.geometry("480x220")
    dlg.grab_set()
    dlg.resizable(False, False)

    ctk.CTkLabel(dlg, text="Se necesita una API Key para procesar imagenes\no PDFs escaneados.",
                 wraplength=440).pack(padx=20, pady=(18, 6))

    frame = ctk.CTkFrame(dlg, fg_color="transparent")
    frame.pack(fill="x", padx=20, pady=4)
    ctk.CTkLabel(frame, text="API Key:", width=70, anchor="e").pack(side="left")
    key_var = ctk.StringVar()
    entry = ctk.CTkEntry(frame, textvariable=key_var, width=320, show="*")
    entry.pack(side="left", padx=(6, 4))
    ctk.CTkButton(frame, text="Ver", width=44,
                  command=lambda: entry.configure(show="" if entry.cget("show") == "*" else "*")
                  ).pack(side="left")

    guardar_var = ctk.BooleanVar(value=True)
    ctk.CTkCheckBox(dlg, text="Guardar en configuracion", variable=guardar_var).pack(pady=(4, 0))

    resultado = {"key": ""}

    def confirmar():
        k = key_var.get().strip()
        resultado["key"] = k
        if k and guardar_var.get():
            cfg = config.load()
            cfg["api_key"] = k
            config.save(cfg)
        dlg.destroy()

    def cancelar():
        dlg.destroy()

    bf = ctk.CTkFrame(dlg, fg_color="transparent")
    bf.pack(pady=10)
    ctk.CTkButton(bf, text="Continuar", command=confirmar, fg_color="#2E7D32").pack(side="left", padx=8)
    ctk.CTkButton(bf, text="Cancelar",  command=cancelar,  fg_color="#C62828").pack(side="left", padx=8)

    entry.focus()
    dlg.wait_window()
    return resultado["key"]


class TabProcesar(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, corner_radius=0, fg_color="transparent")
        self.app = app
        self._archivos = []
        self._facturas_ok = []
        self._facturas_ok_orig = []   # copia original antes de edicion para memoria
        self._facturas_err = []
        self._preview_fpath = None
        self._s3 = None               # referencia al frame del paso 3
        self._build()

    def _build(self):
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # ---- Paso 1: empresa / ejercicio / tipo --------------------------------
        s1 = ctk.CTkFrame(self, corner_radius=10)
        s1.grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 8))
        s1.grid_columnconfigure((0, 1, 2, 3, 4, 5), weight=1)
        ctk.CTkLabel(s1, text="1  Empresa / Ejercicio / Tipo",
                     font=ctk.CTkFont(size=13, weight="bold")).grid(
            row=0, column=0, columnspan=6, sticky="w", padx=15, pady=(12, 6))
        ctk.CTkLabel(s1, text="Empresa:").grid(row=1, column=0, padx=(15, 4), pady=8, sticky="e")
        self.empresa_var = ctk.StringVar()
        self.empresa_cb = ctk.CTkComboBox(s1, variable=self.empresa_var, width=180,
                                          command=self._on_empresa_change)
        self.empresa_cb.grid(row=1, column=1, padx=4, pady=8, sticky="w")
        ctk.CTkButton(s1, text="+ Nueva", width=80,
                      command=self._nueva_empresa).grid(row=1, column=2, padx=4, pady=8, sticky="w")
        ctk.CTkLabel(s1, text="Ejercicio:").grid(row=1, column=3, padx=(10, 4), pady=8, sticky="e")
        self.ejercicio_var = ctk.StringVar()
        self.ejercicio_cb = ctk.CTkComboBox(s1, variable=self.ejercicio_var, width=90,
                                            command=self._on_ejercicio_change)
        self.ejercicio_cb.grid(row=1, column=4, padx=4, pady=8, sticky="w")
        ctk.CTkButton(s1, text="+ Ejercicio", width=90,
                      command=self._nuevo_ejercicio).grid(row=1, column=5, padx=(4, 15), pady=8, sticky="w")
        ctk.CTkLabel(s1, text="Actividad:").grid(row=2, column=0, padx=(15, 4), pady=8, sticky="e")
        self.actividad_var = ctk.StringVar(value="Actividad profesional")
        ctk.CTkEntry(s1, textvariable=self.actividad_var, width=180).grid(
            row=2, column=1, padx=4, pady=8, sticky="w")
        ctk.CTkLabel(s1, text="Tipo:").grid(row=2, column=3, padx=(10, 4), pady=8, sticky="e")
        self.tipo_var = ctk.StringVar(value="Emitidas")
        tf = ctk.CTkFrame(s1, fg_color="transparent")
        tf.grid(row=2, column=4, columnspan=2, padx=4, pady=8, sticky="w")
        ctk.CTkRadioButton(tf, text="Emitidas",  variable=self.tipo_var, value="Emitidas",
                           command=self._on_tipo_change).pack(side="left", padx=6)
        ctk.CTkRadioButton(tf, text="Recibidas", variable=self.tipo_var, value="Recibidas",
                           command=self._on_tipo_change).pack(side="left", padx=6)

        # Fila 3: CIF propio (para que la IA no lo use como NIF de la contraparte)
        self._lbl_cif = ctk.CTkLabel(s1, text="CIF receptor:",
                                      font=ctk.CTkFont(size=11, weight="bold"),
                                      text_color="#E53935")
        self._lbl_cif.grid(row=3, column=0, padx=(15, 4), pady=(0, 8), sticky="e")
        self.nif_empresa_var = ctk.StringVar(value=config.get("nif_empresa", "").strip().upper())
        self._entry_cif = ctk.CTkEntry(s1, textvariable=self.nif_empresa_var, width=160,
                                        placeholder_text="Ej: B12345678")
        self._entry_cif.grid(row=3, column=1, padx=4, pady=(0, 8), sticky="w")
        self._lbl_cif_hint = ctk.CTkLabel(
            s1,
            text="CIF y nombre de la empresa propios — la IA los excluira al identificar la contraparte",
            text_color="#E53935", font=ctk.CTkFont(size=10))
        self._lbl_cif_hint.grid(row=3, column=2, columnspan=4, padx=(4, 15), pady=(0, 8), sticky="w")

        # Fila 4: selector de trimestre del lote
        ctk.CTkLabel(s1, text="Trimestre del lote:",
                     font=ctk.CTkFont(size=11)).grid(row=4, column=0, padx=(15, 4), pady=(0, 10), sticky="e")
        self.trimestre_var = ctk.StringVar(value="1T")
        trim_cb = ctk.CTkComboBox(
            s1, variable=self.trimestre_var, width=240, state="readonly",
            values=["1T  (Enero - Marzo)", "2T  (Abril - Junio)",
                    "3T  (Julio - Septiembre)", "4T  (Octubre - Diciembre)"])
        trim_cb.grid(row=4, column=1, columnspan=3, padx=4, pady=(0, 10), sticky="w")
        ctk.CTkLabel(s1, text="Las facturas anteriores se asignan a este trimestre",
                     text_color="gray", font=ctk.CTkFont(size=10)).grid(
            row=4, column=4, columnspan=2, padx=(4, 15), pady=(0, 10), sticky="w")

        # ---- Paso 2: carpeta y extraccion -------------------------------------
        s2 = ctk.CTkFrame(self, corner_radius=10)
        s2.grid(row=1, column=0, sticky="ew", padx=20, pady=8)
        s2.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(s2, text="2  Facturas a procesar",
                     font=ctk.CTkFont(size=13, weight="bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=15, pady=(12, 6))
        ctk.CTkLabel(s2, text="Carpeta:").grid(row=1, column=0, padx=(15, 4), pady=8, sticky="e")
        self.carpeta_var = ctk.StringVar()
        ctk.CTkEntry(s2, textvariable=self.carpeta_var, state="readonly").grid(
            row=1, column=1, padx=4, pady=8, sticky="ew")
        ctk.CTkButton(s2, text="Examinar...", width=90,
                      command=self._elegir_carpeta).grid(row=1, column=2, padx=4, pady=8)
        ctk.CTkButton(s2, text="Auto", width=70,
                      command=self._carpeta_auto).grid(row=1, column=3, padx=(4, 15), pady=8)
        self.lbl_archivos = ctk.CTkLabel(s2, text="Sin archivos cargados", text_color="gray")
        self.lbl_archivos.grid(row=2, column=0, columnspan=4, padx=15, pady=(0, 8), sticky="w")
        bf2 = ctk.CTkFrame(s2, fg_color="transparent")
        bf2.grid(row=3, column=0, columnspan=4, padx=15, pady=(0, 12), sticky="w")
        self.btn_extraer = ctk.CTkButton(bf2, text="Extraer datos", command=self._extraer,
                                         state="disabled", font=ctk.CTkFont(size=13, weight="bold"))
        self.btn_extraer.pack(side="left", padx=(0, 10))
        self.progress = ctk.CTkProgressBar(bf2, width=200)
        self.progress.pack(side="left", padx=5)
        self.progress.set(0)
        self.lbl_progress = ctk.CTkLabel(bf2, text="")
        self.lbl_progress.pack(side="left", padx=5)

        # ---- Paso 3: tabla revision + panel preview ---------------------------
        s3 = ctk.CTkFrame(self, corner_radius=10)
        s3.grid(row=2, column=0, sticky="nsew", padx=20, pady=(8, 8))
        s3.grid_rowconfigure(1, weight=1)
        s3.grid_columnconfigure(0, weight=1)
        s3.grid_columnconfigure(1, minsize=16)   # columna para vsb
        s3.grid_columnconfigure(2, minsize=0)    # columna para preview (oculta al inicio)
        self._s3 = s3

        hf = ctk.CTkFrame(s3, fg_color="transparent")
        hf.grid(row=0, column=0, columnspan=3, sticky="ew", padx=15, pady=(12, 6))
        hf.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hf, text="3  Revision y edicion",
                     font=ctk.CTkFont(size=13, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(hf, text="Clic para previsualizar  |  Doble clic para editar",
                     font=ctk.CTkFont(size=10), text_color="gray").grid(row=0, column=1, sticky="e", padx=(0, 10))
        # Botones de zoom
        zf = ctk.CTkFrame(hf, fg_color="transparent")
        zf.grid(row=0, column=2, sticky="e")
        ctk.CTkLabel(zf, text="Zoom:", font=ctk.CTkFont(size=10), text_color="gray").pack(side="left", padx=(0, 2))
        ctk.CTkButton(zf, text="−", width=28, height=24,
                      command=lambda: self._zoom_tabla(-1)).pack(side="left", padx=1)
        ctk.CTkButton(zf, text="+", width=28, height=24,
                      command=lambda: self._zoom_tabla(+1)).pack(side="left", padx=1)
        self._tabla_zoom = 9

        self.tabla = self._crear_tabla(s3)
        self.tabla.grid(row=1, column=0, sticky="nsew", padx=(15, 0), pady=(0, 8))
        vsb = ttk.Scrollbar(s3, orient="vertical",   command=self.tabla.yview)
        hsb = ttk.Scrollbar(s3, orient="horizontal", command=self.tabla.xview)
        self.tabla.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        vsb.grid(row=1, column=1, sticky="ns", pady=(0, 8))
        hsb.grid(row=2, column=0, columnspan=2, sticky="ew", padx=(15, 0))

        # Panel de vista previa
        self.preview_frame = ctk.CTkFrame(s3, width=256, corner_radius=8)
        self.preview_frame.grid(row=1, column=2, rowspan=2, sticky="nsew", padx=(6, 15), pady=(0, 8))
        self.preview_frame.grid_propagate(False)
        self.preview_frame.grid_remove()         # oculto hasta que el usuario seleccione una fila
        self._build_preview_panel()

        bot = ctk.CTkFrame(s3, fg_color="transparent")
        bot.grid(row=3, column=0, columnspan=3, padx=15, pady=(4, 12), sticky="ew")
        bot.grid_columnconfigure(0, weight=1)
        self.lbl_resumen = ctk.CTkLabel(bot, text="", font=ctk.CTkFont(size=11))
        self.lbl_resumen.grid(row=0, column=0, sticky="w")
        self.btn_guardar = ctk.CTkButton(
            bot, text="Guardar Excel y procesar archivos",
            command=self._guardar, state="disabled",
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#2E7D32", hover_color="#1B5E20")
        self.btn_guardar.grid(row=0, column=1, sticky="e")
        self._cargar_empresas()
        self._on_tipo_change()   # ajusta visibilidad del campo CIF segun tipo inicial

    # ---- Panel de vista previa -----------------------------------------------

    def _build_preview_panel(self):
        self.preview_frame.grid_rowconfigure(2, weight=1)
        self.preview_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self.preview_frame, text="Vista previa",
                     font=ctk.CTkFont(size=11, weight="bold")).grid(
            row=0, column=0, padx=10, pady=(10, 4), sticky="w")
        self.preview_img_label = ctk.CTkLabel(self.preview_frame, text="", image=None)
        self.preview_img_label.grid(row=1, column=0, padx=10, pady=4)
        self.preview_text = ctk.CTkTextbox(
            self.preview_frame, width=236, height=180,
            state="disabled", font=ctk.CTkFont(size=8), wrap="word")
        self.preview_text.grid(row=2, column=0, padx=10, pady=(0, 6), sticky="nsew")
        ctk.CTkButton(self.preview_frame, text="Abrir en visor", width=236,
                      command=self._abrir_visor).grid(row=3, column=0, padx=10, pady=(0, 10))

    def _on_row_select(self, event):
        sel = self.tabla.selection()
        if not sel:
            return
        row_id = sel[0]
        try:
            idx = int(row_id)
        except ValueError:
            return
        all_facturas = self._facturas_ok + self._facturas_err
        if idx >= len(all_facturas):
            return
        fdata = all_facturas[idx]
        fpath = fdata.get("fpath", "")
        if not fpath:
            return
        self._preview_fpath = fpath
        # Mostrar el panel
        self._s3.grid_columnconfigure(2, minsize=258)
        self.preview_frame.grid()
        self._mostrar_preview(Path(fpath))

    def _mostrar_preview(self, path: Path):
        # Limpiar estado anterior
        self.preview_img_label.configure(image=None, text="")
        self.preview_text.configure(state="normal")
        self.preview_text.delete("1.0", "end")
        self.preview_text.configure(state="disabled")

        if not path.exists():
            self.preview_img_label.configure(text="[Archivo no encontrado]")
            return

        ext = path.suffix.lower()
        if ext in {".jpg", ".jpeg", ".png", ".webp"} and HAS_PIL:
            try:
                img = _PILImage.open(str(path))
                img.thumbnail((236, 200))
                ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(img.width, img.height))
                self.preview_img_label.configure(image=ctk_img, text="")
                self.preview_img_label._ctk_image_ref = ctk_img  # evitar GC
            except Exception as ex:
                self.preview_img_label.configure(text="[Error: " + str(ex)[:40] + "]")
        elif ext in {".jpg", ".jpeg", ".png", ".webp"} and not HAS_PIL:
            self.preview_img_label.configure(text="[Instala Pillow para\nver imagenes]")
        elif ext == ".pdf":
            try:
                import pdfplumber
                with pdfplumber.open(str(path)) as pdf:
                    texto = (pdf.pages[0].extract_text() or "")[:600]
                self.preview_text.configure(state="normal")
                self.preview_text.insert("1.0", texto or "(PDF sin texto extraible)")
                self.preview_text.configure(state="disabled")
            except Exception:
                self.preview_text.configure(state="normal")
                self.preview_text.insert("1.0", "(No se puede leer el PDF)")
                self.preview_text.configure(state="disabled")
        elif ext == ".xml":
            try:
                snippet = path.read_text(encoding="utf-8", errors="ignore")[:600]
                self.preview_text.configure(state="normal")
                self.preview_text.insert("1.0", snippet)
                self.preview_text.configure(state="disabled")
            except Exception:
                self.preview_img_label.configure(text="[Error leyendo XML]")
        else:
            self.preview_img_label.configure(text="[Sin vista previa\npara " + ext + "]")

    def _abrir_visor(self):
        if self._preview_fpath:
            import os
            try:
                os.startfile(self._preview_fpath)
            except Exception:
                pass

    # ---- tabla ---------------------------------------------------------------

    def _crear_tabla(self, parent):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", rowheight=22, font=("Calibri", 9))
        style.configure("Treeview.Heading", font=("Calibri", 9, "bold"))
        cols = ("num", "fecha", "trimestre", "nif", "nombre", "concepto",
                "base_imp", "tipo_iva", "cuota_iva", "importe_irpf", "total_fact", "memoria", "estado")
        tree = ttk.Treeview(parent, columns=cols, show="headings", selectmode="browse")
        hdrs = {
            "num":          ("Num",       50),
            "fecha":        ("Fecha",     90),
            "trimestre":    ("T",         38),
            "nif":          ("NIF",      110),
            "nombre":       ("Nombre",   190),
            "concepto":     ("Concepto", 140),
            "base_imp":     ("Base EUR",  80),
            "tipo_iva":     ("IVA%",      45),
            "cuota_iva":    ("Cuota IVA", 78),
            "importe_irpf": ("IRPF EUR",  68),
            "total_fact":   ("Total EUR", 80),
            "memoria":      ("Mem",       44),
            "estado":       ("Estado",   200),
        }
        for col, (txt, w) in hdrs.items():
            tree.heading(col, text=txt, command=lambda c=col: self._sort_tabla(c))
            tree.column(col, width=w, minwidth=35, anchor="center")
        tree.column("nombre",   anchor="w")
        tree.column("concepto", anchor="w")
        tree.tag_configure("error",   background="#FFCDD2")  # rojo — error de extraccion
        tree.tag_configure("mem",     background="#E8F5E9")  # verde — dato desde memoria
        tree.tag_configure("nif_bad", background="#FFF9C4")  # amarillo — NIF invalido
        tree.tag_configure("even",    background="#F5F5F5")  # gris — fila par normal
        tree.bind("<Double-1>",       self._editar_celda)
        tree.bind("<ButtonRelease-1>", self._on_row_select)
        return tree

    # ---- NIF coloring helper --------------------------------------------------

    def _actualizar_tag_nif(self, row_id, nif):
        """Reaplica el tag de fila integrando el resultado de validacion del NIF."""
        try:
            idx = int(row_id)
        except ValueError:
            return
        all_f = self._facturas_ok + self._facturas_err
        if idx >= len(all_f):
            return
        f = all_f[idx]
        es_err = bool(f.get("error"))
        desde_mem = bool(f.get("_desde_memoria"))
        color_nif = validators.color_nif(nif)
        if es_err:
            tag = "error"
        elif color_nif == "red":
            tag = "nif_bad"
        elif desde_mem:
            tag = "mem"
        elif idx % 2 == 0:
            tag = "even"
        else:
            tag = ""
        self.tabla.item(row_id, tags=(tag,))

    # ---- carga empresas / ejercicios -----------------------------------------

    def _cargar_empresas(self):
        root = Path(config.get("root_folder", ""))
        empresas = file_ops.get_empresas(root) if root.exists() else []
        last = config.get("last_empresa", "")
        self.empresa_cb.configure(values=empresas or ["(sin empresas)"])
        self.empresa_var.set(last if last and last in empresas else (empresas[0] if empresas else ""))
        self._on_empresa_change(self.empresa_var.get())

    def _on_empresa_change(self, val):
        root = Path(config.get("root_folder", ""))
        from datetime import datetime
        anno = str(datetime.now().year)
        ejercicios = file_ops.get_ejercicios(root, val) if root.exists() else []
        if anno not in ejercicios:
            ejercicios = [anno] + ejercicios
        self.ejercicio_cb.configure(values=ejercicios)
        last = config.get("last_ejercicio", anno)
        self.ejercicio_var.set(last if last in ejercicios else ejercicios[0])
        self._refresh_carpeta()

    def _on_tipo_change(self):
        """Actualiza etiqueta del campo CIF segun tipo y refresca carpeta."""
        if self.tipo_var.get() == "Recibidas":
            self._lbl_cif.configure(text="CIF receptor:")
            self._lbl_cif_hint.configure(
                text="NIF/CIF PROPIO del receptor — la IA lo excluira como NIF del proveedor en Recibidas")
        else:
            self._lbl_cif.configure(text="CIF emisor:")
            self._lbl_cif_hint.configure(
                text="NIF/CIF PROPIO del emisor — la IA lo excluira como NIF del cliente en Emitidas")
        self._refresh_carpeta()

    def _on_ejercicio_change(self, val):
        self._refresh_carpeta()

    def _refresh_carpeta(self):
        root = Path(config.get("root_folder", ""))
        empresa = self.empresa_var.get()
        ejercicio = self.ejercicio_var.get()
        tipo = self.tipo_var.get()
        if not empresa or empresa == "(sin empresas)":
            return
        carpeta = file_ops.carpeta_empresa(root, empresa, ejercicio, tipo) / ("1 " + tipo)
        self.carpeta_var.set(str(carpeta))
        self._cargar_archivos_desde_carpeta(carpeta)

    def _carpeta_auto(self):
        self._refresh_carpeta()

    def _elegir_carpeta(self):
        c = filedialog.askdirectory(title="Seleccionar carpeta con facturas")
        if c:
            self.carpeta_var.set(c)
            self._cargar_archivos_desde_carpeta(Path(c))

    def _cargar_archivos_desde_carpeta(self, carpeta):
        self._archivos = file_ops.listar_facturas(carpeta)
        n = len(self._archivos)
        if n:
            n_img = sum(1 for f in self._archivos if Path(f).suffix.lower() in _EXT_IMG)
            extra = (" (" + str(n_img) + " imagenes)") if n_img else ""
            self.lbl_archivos.configure(
                text="OK  " + str(n) + " archivo(s) encontrado(s)" + extra,
                text_color=("green4", "lightgreen"))
            self.btn_extraer.configure(state="normal")
        else:
            self.lbl_archivos.configure(
                text="Sin archivos en la carpeta (PDF/JPG/PNG/WEBP/XML)",
                text_color=("orange3", "orange"))
            self.btn_extraer.configure(state="disabled")
        self._limpiar_tabla()

    # ---- extraccion ----------------------------------------------------------

    def _extraer(self):
        if not self._archivos:
            return
        tiene_imgs = any(Path(f).suffix.lower() in _EXT_IMG for f in self._archivos)
        api_key = config.get("api_key", "").strip()
        if tiene_imgs and not api_key:
            api_key = _pedir_api_key(self)
            if not api_key:
                if not messagebox.askyesno(
                    "Sin API Key",
                    "Sin API Key las imagenes no se podran procesar.\nContinuar solo con PDFs?"
                ):
                    return

        modelo      = config.get("api_model", "claude-opus-4-6")
        provider    = config.get("api_provider", "anthropic")
        base_url    = config.get("api_base_url", "")
        nif_empresa    = self.nif_empresa_var.get().strip().upper()
        nombre_empresa = self.empresa_var.get().strip()
        modo           = self.tipo_var.get().lower()

        # Es obligatorio indicar el CIF propio para que la IA no lo confunda con el de la contraparte
        if not nif_empresa:
            from tkinter import messagebox as _mb
            campo = "CIF receptor" if modo == "recibidas" else "CIF emisor"
            _mb.showwarning(
                campo + " requerido",
                "Indica el NIF/CIF propio de tu empresa en el campo '" + campo + "' "
                "para que la IA no lo confunda con el NIF de la contraparte."
            )
            self._entry_cif.focus()
            return

        # Guardar en config para la proxima vez
        config.set_key("nif_empresa", nif_empresa)

        self.btn_extraer.configure(state="disabled")
        self.btn_guardar.configure(state="disabled")
        self.progress.set(0)
        self._limpiar_tabla()
        # Ocultar preview al iniciar nueva extraccion
        self.preview_frame.grid_remove()
        if self._s3:
            self._s3.grid_columnconfigure(2, minsize=0)

        def run():
            def cb(i, total, fname):
                self.after(0, lambda: self._update_progress(i, total, fname))
            ok, err = extractor.extraer_lote(
                self._archivos, modo, api_key, modelo, provider, base_url,
                callback=cb, nif_empresa=nif_empresa, nombre_empresa=nombre_empresa)
            self.after(0, lambda: self._extraccion_completa(ok, err))

        threading.Thread(target=run, daemon=True).start()

    def _update_progress(self, i, total, fname):
        self.progress.set((i + 1) / max(total, 1))
        self.lbl_progress.configure(text=str(i + 1) + "/" + str(total) + " - " + fname[:30])

    def _extraccion_completa(self, ok, err):
        self._facturas_ok_orig = copy.deepcopy(ok)

        for f in ok:
            mem.aplicar_memoria(f)
            orig = next((o for o in self._facturas_ok_orig if o.get("nif") == f.get("nif")), {})
            f["_desde_memoria"] = any(
                str(f.get(c)) != str(orig.get(c, ""))
                for c in mem.CAMPOS_APRENDIBLES
            )

        # Aplicar logica de trimestre segun selector del usuario
        self._aplicar_trimestre(ok)
        self._aplicar_trimestre(err)

        self._facturas_ok = ok
        self._facturas_err = err
        self.progress.set(1)
        self.lbl_progress.configure(
            text="OK  " + str(len(ok)) + " OK, " + str(len(err)) + " error(es)")
        self._poblar_tabla(ok, err)
        if ok:
            self.btn_guardar.configure(state="normal")
        self.btn_extraer.configure(state="normal")
        # Mostrar detalle de errores si los hay
        if err:
            msgs = []
            for f in err[:5]:
                msgs.append((f.get("fname", "?"))[:30] + ":\n  " + str(f.get("error", ""))[:120])
            if len(err) > 5:
                msgs.append("... y " + str(len(err) - 5) + " mas")
            messagebox.showwarning(
                str(len(err)) + " error(es) en la extraccion",
                "\n\n".join(msgs)
            )

    # ---- tabla: poblar / editar / ordenar ------------------------------------

    def _limpiar_tabla(self):
        for item in self.tabla.get_children():
            self.tabla.delete(item)
        self.lbl_resumen.configure(text="")

    def _poblar_tabla(self, ok, err):
        self._limpiar_tabla()
        for i, f in enumerate(ok + err):
            es_err = bool(f.get("error"))
            desde_mem = bool(f.get("_desde_memoria"))
            nif = str(f.get("nif", ""))
            color_nif = validators.color_nif(nif) if nif else "gray"
            if es_err:
                tag = "error"
            elif color_nif == "red":
                tag = "nif_bad"
            elif desde_mem:
                tag = "mem"
            elif i % 2 == 0:
                tag = "even"
            else:
                tag = ""
            self.tabla.insert("", "end", iid=str(i), tags=(tag,), values=(
                f.get("num_factura", ""),
                f.get("fecha", ""),
                f.get("trimestre", ""),
                nif,
                f.get("nombre", ""),
                f.get("concepto", ""),
                "{:.2f}".format(f.get("base_imp", 0)),
                f.get("tipo_iva", ""),
                "{:.2f}".format(f.get("cuota_iva", 0)),
                "{:.2f}".format(f.get("importe_irpf", 0)),
                "{:.2f}".format(f.get("total_fact", 0)),
                "M" if desde_mem else "",
                (f.get("error") or "ERROR")[:40] if es_err else "OK",
            ))
        base = sum(f.get("base_imp", 0) for f in ok)
        iva  = sum(f.get("cuota_iva", 0) for f in ok)
        tot  = sum(f.get("total_fact", 0) for f in ok)
        mem_count = sum(1 for f in ok if f.get("_desde_memoria"))
        extra = ("  |  " + str(mem_count) + " desde memoria") if mem_count else ""
        self.lbl_resumen.configure(
            text=(str(len(ok)) + " facturas OK  |  Base: " +
                  "{:,.2f}".format(base) + " EUR  |  IVA: " +
                  "{:,.2f}".format(iva) + " EUR  |  Total: " +
                  "{:,.2f}".format(tot) + " EUR" + extra +
                  (("  |  " + str(len(err)) + " error(es)") if err else "")))

    def _sort_tabla(self, col):
        items = [(self.tabla.set(k, col), k) for k in self.tabla.get_children("")]
        try:
            items.sort(key=lambda t: float(t[0].replace(",", ".")))
        except ValueError:
            items.sort(key=lambda t: t[0].lower())
        for idx, (_, k) in enumerate(items):
            self.tabla.move(k, "", idx)

    def _editar_celda(self, event):
        region = self.tabla.identify("region", event.x, event.y)
        if region != "cell":
            return
        col_id  = self.tabla.identify_column(event.x)
        row_id  = self.tabla.identify_row(event.y)
        col_num = int(col_id.replace("#", "")) - 1
        cols    = self.tabla["columns"]
        if col_num < 0 or col_num >= len(cols):
            return
        bbox = self.tabla.bbox(row_id, col_id)
        if not bbox:
            return
        x, y, w, h = bbox
        valor = self.tabla.set(row_id, cols[col_num])
        # ttk.Entry es compatible con ttk.Treeview; ctk.CTkEntry no funciona bien aqui
        from tkinter import ttk as _ttk
        entry = _ttk.Entry(self.tabla)
        entry.place(x=x, y=y, width=w, height=h)
        entry.insert(0, valor)
        entry.select_range(0, "end")
        entry.focus_set()

        def confirmar(e=None):
            nuevo = entry.get()
            self.tabla.set(row_id, cols[col_num], nuevo)
            idx = int(row_id)
            if idx < len(self._facturas_ok):
                campo_map = {
                    "num":          "num_factura",
                    "fecha":        "fecha",
                    "trimestre":    "trimestre",
                    "nif":          "nif",
                    "nombre":       "nombre",
                    "concepto":     "concepto",
                    "base_imp":     "base_imp",
                    "tipo_iva":     "tipo_iva",
                    "cuota_iva":    "cuota_iva",
                    "importe_irpf": "importe_irpf",
                    "total_fact":   "total_fact",
                }
                campo = campo_map.get(cols[col_num])
                if campo:
                    try:
                        val = float(nuevo) if campo in (
                            "base_imp", "cuota_iva", "importe_irpf", "total_fact") else nuevo
                    except Exception:
                        val = nuevo
                    self._facturas_ok[idx][campo] = val
                    if cols[col_num] == "nif":
                        self._actualizar_tag_nif(row_id, nuevo)
            entry.destroy()

        entry.bind("<Return>", confirmar)
        entry.bind("<Escape>", lambda e: entry.destroy())
        entry.bind("<FocusOut>", confirmar)

    # ---- deteccion de duplicados ---------------------------------------------

    def _detectar_duplicados(self, empresa, ejercicio, tipo):
        lotes = database.get_lotes()
        registradas_num = set()    # (num_factura, nif)
        registradas_imp = set()    # (fecha, total_redondeado, nif) — para facturas sin numero
        for lote in lotes:
            if lote.get("empresa") != empresa:
                continue
            if lote.get("ejercicio") != ejercicio:
                continue
            if lote.get("tipo", "").lower() != tipo.lower():
                continue
            try:
                facts = json.loads(lote.get("facturas_json") or "[]")
                for f in facts:
                    num = str(f.get("num_factura", "")).strip()
                    nif = str(f.get("nif", "")).strip()
                    fecha = str(f.get("fecha", "")).strip()
                    total = round(float(f.get("total_fact", 0) or 0), 2)
                    if num:
                        registradas_num.add((num, nif))
                    if fecha and total:
                        registradas_imp.add((fecha, total, nif))
            except Exception:
                pass
        duplicados = []
        for f in self._facturas_ok:
            num   = str(f.get("num_factura", "")).strip()
            nif   = str(f.get("nif", "")).strip()
            fecha = str(f.get("fecha", "")).strip()
            total = round(float(f.get("total_fact", 0) or 0), 2)
            if num and (num, nif) in registradas_num:
                duplicados.append(f)
            elif not num and fecha and total and (fecha, total, nif) in registradas_imp:
                duplicados.append(f)
        return duplicados

    # ---- exportar PDF resumen ------------------------------------------------

    def _exportar_pdf_resumen(self, path, empresa, ejercicio, tipo, actividad):
        from fpdf import FPDF
        from datetime import datetime
        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 10, _safe_str("Resumen Facturas " + tipo + " - " + empresa), ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 7, _safe_str("Ejercicio: " + ejercicio + "  |  Actividad: " + actividad), ln=True)
        pdf.cell(0, 7, "Generado: " + datetime.now().strftime("%d/%m/%Y %H:%M"), ln=True)
        pdf.ln(4)
        col_w = [20, 26, 70, 26, 18, 30]
        headers = ["Num", "Fecha", "Nombre / NIF", "Base EUR", "IVA%", "Total EUR"]
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_fill_color(41, 98, 255)
        pdf.set_text_color(255, 255, 255)
        for i, h in enumerate(headers):
            pdf.cell(col_w[i], 7, h, border=1, fill=True)
        pdf.ln()
        pdf.set_font("Helvetica", "", 8)
        pdf.set_text_color(0, 0, 0)
        total_base = 0.0
        total_tot  = 0.0
        for i, f in enumerate(self._facturas_ok):
            fill = (i % 2 == 0)
            pdf.set_fill_color(245, 245, 245)
            nombre_nif = _safe_str(
                str(f.get("nombre", ""))[:24] + " (" + str(f.get("nif", "")) + ")")[:38]
            base = float(f.get("base_imp", 0))
            tot  = float(f.get("total_fact", 0))
            total_base += base
            total_tot  += tot
            row_vals = [
                _safe_str(str(f.get("num_factura", ""))[:8]),
                _safe_str(f.get("fecha", "")),
                nombre_nif,
                "{:.2f}".format(base),
                str(f.get("tipo_iva", "")),
                "{:.2f}".format(tot),
            ]
            for j, v in enumerate(row_vals):
                pdf.cell(col_w[j], 6, v, border=1, fill=fill)
            pdf.ln()
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_fill_color(200, 230, 200)
        pdf.cell(sum(col_w[:3]), 7, "TOTALES", border=1, fill=True)
        pdf.cell(col_w[3], 7, "{:.2f}".format(total_base), border=1, fill=True)
        pdf.cell(col_w[4], 7, "", border=1, fill=True)
        pdf.cell(col_w[5], 7, "{:.2f}".format(total_tot), border=1, fill=True)
        pdf.ln()
        pdf.output(str(path))

    # ---- guardar -------------------------------------------------------------

    def _guardar(self):
        if not self._facturas_ok:
            messagebox.showwarning("Sin datos", "No hay facturas correctas para guardar.")
            return
        empresa   = self.empresa_var.get()
        ejercicio = self.ejercicio_var.get()
        tipo      = self.tipo_var.get()
        actividad = self.actividad_var.get() or "Actividad"
        modo      = tipo.lower()
        root      = Path(config.get("root_folder", ""))
        base_tipo = file_ops.carpeta_empresa(root, empresa, ejercicio, tipo)
        slug      = empresa.replace(" ", "")[:12]
        excel_path = base_tipo / (ejercicio + "_" + empresa + "_" + slug + "_" + tipo.upper() + ".xlsx")
        log_path   = base_tipo / (ejercicio + "_" + empresa + "_" + slug + "_LOG_" + tipo.upper() + ".txt")
        pdf_path   = base_tipo / (ejercicio + "_" + empresa + "_" + slug + "_" + tipo.upper() + "_RESUMEN.pdf")

        duplicados = self._detectar_duplicados(empresa, ejercicio, tipo)
        if duplicados:
            msg = "ATENCION: Posibles duplicados detectados:\n\n"
            for d in duplicados[:5]:
                msg += "  Num: " + str(d.get("num_factura", "")) + "  NIF: " + str(d.get("nif", "")) + "\n"
            if len(duplicados) > 5:
                msg += "  ... y " + str(len(duplicados) - 5) + " mas\n"
            msg += "\nContinuar de todos modos?"
            if not messagebox.askyesno("Duplicados detectados", msg, icon="warning"):
                return

        try:
            excel_aeat.generar_excel(self._facturas_ok, excel_path, modo, ejercicio, actividad, empresa)
            carpeta_origen = Path(self.carpeta_var.get())
            res_mov = file_ops.procesar_archivos(self._facturas_ok, self._facturas_err, carpeta_origen, base_tipo, tipo)
            if res_mov.get("errores"):
                messagebox.showwarning(
                    "Aviso: archivos no movidos",
                    "Algunos archivos no se pudieron mover:\n\n" +
                    "\n".join(res_mov["errores"][:8])
                )
            self._generar_log(log_path, empresa, ejercicio, tipo, actividad)
            database.guardar_lote(empresa, "", ejercicio, tipo, self._facturas_ok,
                                  str(excel_path), str(log_path), len(self._facturas_err))
            mem.guardar_lote_validado(self._facturas_ok_orig, self._facturas_ok, modo)
            if HAS_FPDF:
                try:
                    self._exportar_pdf_resumen(pdf_path, empresa, ejercicio, tipo, actividad)
                except Exception:
                    pass
            config.set_key("last_empresa", empresa)
            config.set_key("last_ejercicio", ejercicio)
            self.app.refresh_historial()
            self.app.refresh_dashboard()
            msg_fin = (str(len(self._facturas_ok)) + " facturas registradas\n" +
                       str(len(self._facturas_err)) + " errores")
            if HAS_FPDF:
                msg_fin += "\nResumen PDF generado"
            msg_fin += "\n\nAbrir el Excel ahora?"
            if messagebox.askyesno("Completado", msg_fin):
                import os
                try:
                    os.startfile(str(excel_path))
                except Exception:
                    pass
        except Exception as e:
            messagebox.showerror("Error", "Error al guardar:\n" + str(e))

    def _generar_log(self, log_path, empresa, ejercicio, tipo, actividad):
        from datetime import datetime
        sep = "-" * 70
        lines = [
            "=" * 70,
            "LIBRO REGISTRO FACTURAS " + tipo.upper() + " - LOG",
            "=" * 70,
            "Empresa:   " + empresa,
            "Ejercicio: " + ejercicio,
            "Actividad: " + actividad,
            "Procesado: " + datetime.now().strftime("%d/%m/%Y %H:%M"),
            "Facturas:  " + str(len(self._facturas_ok)) + " OK / " + str(len(self._facturas_err)) + " error(es)",
            "", sep,
        ]
        for f in self._facturas_ok:
            lines.append(
                str(f.get("num_factura", ""))[:8].ljust(8) + "  " +
                f.get("fecha", "").ljust(12) + "  " +
                f.get("trimestre", "").ljust(3) + "  " +
                f.get("nif", "").ljust(14) + "  " +
                str(f.get("nombre", ""))[:30].ljust(30) + "  " +
                "{:>10,.2f}".format(f.get("base_imp", 0)) + "  " +
                "{:>10,.2f}".format(f.get("total_fact", 0))
            )
        log_path.write_text("\n".join(lines), encoding="utf-8")

    def _nueva_empresa(self):
        dlg = ctk.CTkInputDialog(text="Nombre de la nueva empresa:", title="Nueva empresa")
        nombre = dlg.get_input()
        if not nombre:
            return
        root = Path(config.get("root_folder", ""))
        ejercicio = self.ejercicio_var.get() or "2026"
        file_ops.crear_estructura(root, nombre.strip(), ejercicio)
        self._cargar_empresas()
        self.empresa_var.set(nombre.strip())
        self._refresh_carpeta()
        messagebox.showinfo("Creada", "Estructura creada para:\n" + nombre)

    def _nuevo_ejercicio(self):
        dlg = ctk.CTkInputDialog(text="Anno del nuevo ejercicio (ej. 2027):", title="Nuevo ejercicio")
        anno = dlg.get_input()
        if not anno or not anno.isdigit():
            return
        root = Path(config.get("root_folder", ""))
        empresa = self.empresa_var.get()
        file_ops.crear_estructura(root, empresa, anno.strip())
        self._on_empresa_change(empresa)
        self.ejercicio_var.set(anno.strip())
        self._refresh_carpeta()
        messagebox.showinfo("Creado", "Carpetas creadas para " + empresa + " / " + anno)

    # ---- zoom de la tabla ---------------------------------------------------

    def _zoom_tabla(self, delta: int):
        self._tabla_zoom = max(7, min(16, self._tabla_zoom + delta))
        z = self._tabla_zoom
        style = ttk.Style()
        style.configure("Treeview", rowheight=z * 2 + 6, font=("Calibri", z))
        style.configure("Treeview.Heading", font=("Calibri", z, "bold"))
        # Forzar redibujado
        self.tabla.update_idletasks()

    # ---- logica de trimestre del lote ----------------------------------------

    def _aplicar_trimestre(self, facturas: list):
        """
        Aplica la regla del selector de trimestre del lote:
        - Si la fecha de la factura es <= fin del trimestre seleccionado → trimestre del lote
        - Si la fecha es posterior (trimestre futuro) → trimestre real de la factura
        """
        from datetime import date as _date
        import re as _re

        trim_sel_raw = self.trimestre_var.get()           # "1T  (Enero - Marzo)" etc.
        trim_sel = trim_sel_raw[:2].strip()               # "1T" / "2T" / "3T" / "4T"
        try:
            ejercicio_year = int(self.ejercicio_var.get())
        except (ValueError, AttributeError):
            from datetime import datetime
            ejercicio_year = datetime.now().year

        trim_ends = {
            "1T": _date(ejercicio_year, 3, 31),
            "2T": _date(ejercicio_year, 6, 30),
            "3T": _date(ejercicio_year, 9, 30),
            "4T": _date(ejercicio_year, 12, 31),
        }
        end_date = trim_ends.get(trim_sel, trim_ends["4T"])

        def _trim_de_mes(mes: int) -> str:
            if mes <= 3:  return "1T"
            if mes <= 6:  return "2T"
            if mes <= 9:  return "3T"
            return "4T"

        for f in facturas:
            fecha_str = f.get("fecha", "")
            m = _re.search(r"(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})", fecha_str)
            if not m:
                f["trimestre"] = trim_sel    # sin fecha clara → trimestre del lote
                continue
            try:
                d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                fact_date = _date(y, mo, d)
            except ValueError:
                f["trimestre"] = trim_sel
                continue

            if fact_date <= end_date:
                f["trimestre"] = trim_sel
            else:
                f["trimestre"] = _trim_de_mes(mo)

    def on_show(self):
        self._cargar_empresas()
