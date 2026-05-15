"""
ui/tab_memoria.py - Gestion de la memoria automatica de clientes/proveedores.
"""
from tkinter import ttk, messagebox, simpledialog
import customtkinter as ctk
import memoria as mem


class TabMemoria(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, corner_radius=0, fg_color="transparent")
        self.app = app
        self._build()

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        hdr = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 8))
        hdr.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hdr, text="Memoria automatica",
                     font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(hdr,
                     text="La app aprende de tus correcciones. Consulta, edita o borra lo aprendido.",
                     text_color="gray", font=ctk.CTkFont(size=10)).grid(row=1, column=0, sticky="w")
        bf = ctk.CTkFrame(hdr, fg_color="transparent")
        bf.grid(row=0, column=1, rowspan=2, sticky="e")
        ctk.CTkButton(bf, text="Actualizar", width=100, command=self.on_show).pack(side="left", padx=4)
        ctk.CTkButton(bf, text="Editar nombre", width=110, command=self._editar_nombre).pack(side="left", padx=4)
        ctk.CTkButton(bf, text="Eliminar NIF", width=100,
                      fg_color="#C62828", hover_color="#8B0000",
                      command=self._eliminar).pack(side="left", padx=4)
        frame = ctk.CTkFrame(self, corner_radius=10)
        frame.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 10))
        frame.grid_rowconfigure(0, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", rowheight=22, font=("Calibri", 9))
        style.configure("Treeview.Heading", font=("Calibri", 9, "bold"))
        cols = ("nif","nombre","concepto","tipo_iva","tipo_irpf","veces","ultima_vez")
        self.tabla = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse")
        hdrs = {
            "nif":       ("NIF",         120),
            "nombre":    ("Nombre",      220),
            "concepto":  ("Concepto habitual", 180),
            "tipo_iva":  ("IVA%",         55),
            "tipo_irpf": ("IRPF%",        55),
            "veces":     ("Visto",        55),
            "ultima_vez":("Ultima vez",  140),
        }
        for col, (txt, w) in hdrs.items():
            self.tabla.heading(col, text=txt, command=lambda c=col: self._sort(c))
            self.tabla.column(col, width=w, minwidth=40,
                              anchor="w" if col in ("nombre","concepto") else "center")
        self.tabla.tag_configure("even", background="#F5F5F5")
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self.tabla.yview)
        hsb = ttk.Scrollbar(frame, orient="horizontal", command=self.tabla.xview)
        self.tabla.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tabla.grid(row=0, column=0, sticky="nsew", padx=(8,0), pady=8)
        vsb.grid(row=0, column=1, sticky="ns", pady=8)
        hsb.grid(row=1, column=0, sticky="ew", padx=(8,0))
        self.lbl_total = ctk.CTkLabel(self, text="", text_color="gray", font=ctk.CTkFont(size=10))
        self.lbl_total.grid(row=2, column=0, sticky="w", padx=24, pady=(0,8))
        self.on_show()

    def on_show(self):
        for item in self.tabla.get_children(): self.tabla.delete(item)
        conocidos = mem.listar_conocidos()
        for i, row in enumerate(conocidos):
            tag = "even" if i % 2 == 0 else ""
            self.tabla.insert("", "end", iid=row["nif"], tags=(tag,), values=(
                row.get("nif",""), row.get("nombre",""), row.get("concepto",""),
                row.get("tipo_iva",""), row.get("tipo_irpf",""),
                row.get("veces",""), (row.get("ultima_vez") or "")[:16],
            ))
        s = len(conocidos); self.lbl_total.configure(text=str(s) + " NIF" + ("s" if s > 1 else "") + " en memoria")

    def _sel_nif(self) -> str:
        sel = self.tabla.selection()
        return sel[0] if sel else ""

    def _editar_nombre(self):
        nif = self._sel_nif()
        if not nif:
            messagebox.showwarning("Sin seleccion", "Selecciona un NIF primero."); return
        actual = self.tabla.set(nif, "nombre")
        nuevo = simpledialog.askstring("Editar nombre", "Nombre para " + nif + ":",
                                       initialvalue=actual, parent=self)
        if nuevo is None: return
        nuevo = nuevo.strip()
        if not nuevo:
            messagebox.showwarning("Sin valor", "El nombre no puede estar vacio."); return
        mem.actualizar_campo(nif, "nombre", nuevo)
        self.on_show()

    def _eliminar(self):
        nif = self._sel_nif()
        if not nif:
            messagebox.showwarning("Sin seleccion", "Selecciona un NIF primero."); return
        nombre = self.tabla.set(nif, "nombre")
        msg = "Eliminar memoria de:\n" + nif + "  " + nombre + "\n\nEsta accion no se puede deshacer."
        if not messagebox.askyesno("Confirmar", msg): return
        mem.olvidar(nif)
        self.on_show()

    def _sort(self, col):
        items = [(self.tabla.set(k, col), k) for k in self.tabla.get_children("")]
        try:
            items.sort(key=lambda t: float(t[0]) if t[0] else 0, reverse=True)
        except ValueError:
            items.sort(key=lambda t: t[0].lower())
        for idx, (_, k) in enumerate(items): self.tabla.move(k, "", idx)