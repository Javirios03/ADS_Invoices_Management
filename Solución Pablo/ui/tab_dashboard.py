"""
ui/tab_dashboard.py — Dashboard con gráficos y estadísticas
"""
import customtkinter as ctk
import database

try:
    import matplotlib
    matplotlib.use("TkAgg")
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    HAS_MPL = True
except ImportError:
    HAS_MPL = False


class TabDashboard(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, corner_radius=0, fg_color="transparent")
        self.app = app; self._build()

    def _build(self):
        self.grid_rowconfigure(2, weight=1); self.grid_columnconfigure(0, weight=1)
        hdr = ctk.CTkFrame(self, corner_radius=10)
        hdr.grid(row=0, column=0, sticky="ew", padx=20, pady=(20,8))
        hdr.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hdr, text="📊  Dashboard — Estadísticas", font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=15, pady=12)
        ctk.CTkButton(hdr, text="↺ Actualizar", width=110, command=self.refresh).grid(row=0, column=1, padx=15, pady=12)

        kf = ctk.CTkFrame(self, corner_radius=10)
        kf.grid(row=1, column=0, sticky="ew", padx=20, pady=(0,8))
        self.kpi_labels = {}
        for i, (k, lbl) in enumerate([("total_lotes","📦 Lotes"),("total_facturas","🧾 Facturas"),("base_total","💶 Base total"),("iva_total","📋 IVA total")]):
            card = ctk.CTkFrame(kf, corner_radius=8)
            card.grid(row=0, column=i, padx=10, pady=12, sticky="ew"); kf.grid_columnconfigure(i, weight=1)
            ctk.CTkLabel(card, text=lbl, font=ctk.CTkFont(size=11), text_color="gray").pack(pady=(10,2))
            lv = ctk.CTkLabel(card, text="0", font=ctk.CTkFont(size=18, weight="bold"))
            lv.pack(pady=(2,10)); self.kpi_labels[k] = lv

        if HAS_MPL:
            cf = ctk.CTkFrame(self, corner_radius=10)
            cf.grid(row=2, column=0, sticky="nsew", padx=20, pady=(0,15))
            cf.grid_rowconfigure(0, weight=1); cf.grid_columnconfigure((0,1), weight=1)
            self._fig = Figure(figsize=(10,4), dpi=90, facecolor="#2b2b2b")
            self._ax1 = self._fig.add_subplot(121); self._ax2 = self._fig.add_subplot(122)
            self._canvas = FigureCanvasTkAgg(self._fig, master=cf)
            self._canvas.get_tk_widget().grid(row=0, column=0, columnspan=2, sticky="nsew", padx=10, pady=10)
        else:
            ctk.CTkLabel(self, text="Instala matplotlib para ver gráficos:\npip install matplotlib",
                         font=ctk.CTkFont(size=12)).grid(row=2, column=0, pady=30)
        self.refresh()

    def refresh(self):
        stats = database.get_stats(); total = stats.get("total",{})
        n_lotes = total.get("n",0) or 0; base = total.get("base",0) or 0; iva = total.get("iva",0) or 0
        n_fact  = sum(e.get("n",0) for e in stats.get("por_empresa",[]))
        self.kpi_labels["total_lotes"].configure(text=str(n_lotes))
        self.kpi_labels["total_facturas"].configure(text=str(n_fact))
        self.kpi_labels["base_total"].configure(text=f"{base:,.2f} €")
        self.kpi_labels["iva_total"].configure(text=f"{iva:,.2f} €")
        if HAS_MPL: self._draw_charts(stats)

    def _draw_charts(self, stats):
        fg = "#e0e0e0"; bg = "#2b2b2b"
        for ax in (self._ax1, self._ax2): ax.clear(); ax.set_facecolor("#3c3c3c")
        por_empresa = stats.get("por_empresa",[])
        if por_empresa:
            nombres = [e["empresa"][:18] for e in por_empresa[:8]]
            valores = [e["base"] or 0 for e in por_empresa[:8]]
            bars = self._ax1.barh(nombres, valores, color="#42A5F5", edgecolor="none")
            self._ax1.set_xlabel("Base imponible (€)", color=fg, fontsize=8)
            self._ax1.set_title("Base por empresa", color=fg, fontsize=10, pad=6)
            self._ax1.tick_params(colors=fg, labelsize=8); self._ax1.spines[:].set_visible(False)
            for bar, v in zip(bars, valores):
                self._ax1.text(bar.get_width() + max(valores)*0.01, bar.get_y()+bar.get_height()/2,
                               f"{v:,.0f} €", va="center", color=fg, fontsize=7)
        else:
            self._ax1.text(0.5,0.5,"Sin datos",ha="center",va="center",color=fg,transform=self._ax1.transAxes)
        self._ax1.set_title("Base por empresa", color=fg, fontsize=10)
        por_tipo = stats.get("por_tipo",[])
        if por_tipo:
            etiquetas = [t["tipo"] for t in por_tipo]; valores = [t["base"] or 0 for t in por_tipo]
            self._ax2.pie(valores, labels=etiquetas, autopct="%1.0f%%",
                          colors=["#66BB6A","#42A5F5","#FFA726"][:len(etiquetas)],
                          textprops={"color":fg,"fontsize":9})
            self._ax2.set_title("Emitidas vs Recibidas", color=fg, fontsize=10, pad=6)
        else:
            self._ax2.text(0.5,0.5,"Sin datos",ha="center",va="center",color=fg,transform=self._ax2.transAxes)
            self._ax2.set_title("Emitidas vs Recibidas", color=fg, fontsize=10)
        self._fig.patch.set_facecolor(bg); self._fig.tight_layout(pad=2); self._canvas.draw()

    def on_show(self): self.refresh()
