"""
ui/tab_historial.py — Panel de historial de lotes procesados
"""
from tkinter import ttk, messagebox
import customtkinter as ctk
import database


class TabHistorial(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, corner_radius=0, fg_color="transparent")
        self.app = app
        self._build()

    def _build(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        hdr = ctk.CTkFrame(self, corner_radius=10)
        hdr.grid(row=0, column=0, sticky="ew", padx=20, pady=(20,8))
        hdr.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hdr, text="📋  Historial de lotes procesados", font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=15, pady=12)
        ctk.CTkButton(hdr, text="↺ Actualizar", width=110, command=self.refresh).grid(row=0, column=1, padx=15, pady=12)

        frame = ctk.CTkFrame(self, corner_radius=10)
        frame.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0,8))
        frame.grid_rowconfigure(0, weight=1); frame.grid_columnconfigure(0, weight=1)

        cols = ("fecha","empresa","ejercicio","tipo","n_fact","base","iva","total","errores")
        style = ttk.Style(); style.theme_use("clam")
        style.configure("Hist.Treeview", rowheight=24, font=("Calibri",10))
        style.configure("Hist.Treeview.Heading", font=("Calibri",10,"bold"))
        self.tree = ttk.Treeview(frame, columns=cols, show="headings", style="Hist.Treeview", selectmode="browse")
        hdrs = {"fecha":("Fecha",140),"empresa":("Empresa",180),"ejercicio":("Ejercicio",80),
                "tipo":("Tipo",90),"n_fact":("Facturas",80),"base":("Base €",110),
                "iva":("IVA €",100),"total":("Total €",110),"errores":("Errores",70)}
        for col,(txt,w) in hdrs.items():
            self.tree.heading(col, text=txt); self.tree.column(col, width=w, anchor="center")
        self.tree.column("empresa", anchor="w")
        self.tree.tag_configure("even", background="#F5F5F5"); self.tree.tag_configure("err", background="#FFCDD2")
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(10,0), pady=10)
        vsb.grid(row=0, column=1, sticky="ns", pady=10, padx=(0,10))

        br = ctk.CTkFrame(self, fg_color="transparent")
        br.grid(row=2, column=0, padx=20, pady=(0,15), sticky="ew"); br.grid_columnconfigure(0, weight=1)
        self.lbl_sel = ctk.CTkLabel(br, text="", text_color="gray")
        self.lbl_sel.grid(row=0, column=0, sticky="w")
        ctk.CTkButton(br, text="🗑️ Eliminar seleccionado", width=190,
                      fg_color="#C62828", hover_color="#B71C1C", command=self._eliminar).grid(row=0, column=1, padx=5)
        ctk.CTkButton(br, text="📁 Abrir Excel", width=130, command=self._abrir_excel).grid(row=0, column=2, padx=5)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.refresh()

    def refresh(self):
        for item in self.tree.get_children(): self.tree.delete(item)
        for i, lote in enumerate(database.get_lotes()):
            tag = "err" if lote.get("num_errores",0) > 0 else ("even" if i%2==0 else "")
            self.tree.insert("","end", iid=str(lote["id"]), tags=(tag,), values=(
                lote.get("fecha",""), lote.get("empresa",""), lote.get("ejercicio",""),
                lote.get("tipo",""), lote.get("num_facturas",0),
                f"{lote.get('base_total',0):,.2f}", f"{lote.get('iva_total',0):,.2f}",
                f"{lote.get('total_fact',0):,.2f}", lote.get("num_errores",0)))

    def _on_select(self, _):
        sel = self.tree.selection()
        if sel:
            lote = next((l for l in database.get_lotes() if l["id"] == int(sel[0])), None)
            if lote:
                self.lbl_sel.configure(text=f"{lote['empresa']} / {lote['ejercicio']} / {lote['tipo']}  —  {lote['num_facturas']} facturas  —  Base: {lote['base_total']:,.2f} €")

    def _eliminar(self):
        sel = self.tree.selection()
        if not sel: messagebox.showinfo("Sin selección","Selecciona un lote."); return
        if messagebox.askyesno("Confirmar","¿Eliminar este registro del historial?\n(No borra los archivos.)"):
            database.eliminar_lote(int(sel[0])); self.refresh(); self.app.refresh_dashboard()

    def _abrir_excel(self):
        sel = self.tree.selection()
        if not sel: return
        lote = next((l for l in database.get_lotes() if l["id"] == int(sel[0])), None)
        if lote and lote.get("excel_path"):
            import os
            try: os.startfile(lote["excel_path"])
            except: pass

    def on_show(self): self.refresh()
