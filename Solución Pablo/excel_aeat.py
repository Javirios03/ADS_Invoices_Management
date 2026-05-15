"""
excel_aeat.py — Generación de Libros Registro AEAT (Recibidas / Emitidas)
"""
from pathlib import Path
from datetime import datetime
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

BLUE = "1F3864"; GREEN_H = "375623"; WHITE = "FFFFFF"
ROW_BLUE = "DCE6F1"; TOTAL_FILL = "BDD7EE"
THIN = Side(style="thin", color="000000")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _hfill(col_0, green_cols):
    return PatternFill("solid", fgColor=GREEN_H if col_0 in green_cols else BLUE)

def _hfont():
    return Font(name="Calibri", bold=True, color=WHITE, size=9)

def _write_headers(ws, columnas, green_cols):
    groups = []
    i = 0
    while i < len(columnas):
        r1, r2, w = columnas[i]
        if r1 == "":
            if groups:
                gs, ge, gr1, subs = groups[-1]
                groups[-1] = (gs, i, gr1, subs + [r2])
            i += 1; continue
        j = i + 1; subs = [r2]
        while j < len(columnas) and columnas[j][0] == "":
            subs.append(columnas[j][1]); j += 1
        groups.append((i, j - 1, r1, subs)); i = j

    col_cursor = 1
    for gs, ge, gr1, subs in groups:
        n = ge - gs + 1; start = col_cursor
        if n == 1:
            if not subs[0]:
                ws.merge_cells(start_row=1, start_column=start, end_row=2, end_column=start)
            c = ws.cell(1, start, gr1)
            c.fill = _hfill(gs, green_cols); c.font = _hfont()
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c.border = BORDER
            if subs[0]:
                c2 = ws.cell(2, start, subs[0])
                c2.fill = _hfill(gs, green_cols); c2.font = _hfont()
                c2.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c2.border = BORDER
            col_cursor += 1
        else:
            ws.merge_cells(start_row=1, start_column=start, end_row=1, end_column=start + n - 1)
            c1 = ws.cell(1, start, gr1)
            c1.fill = _hfill(gs, green_cols); c1.font = _hfont()
            c1.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c1.border = BORDER
            for k, sub in enumerate(subs):
                c2 = ws.cell(2, start + k, sub or "")
                c2.fill = _hfill(gs + k, green_cols); c2.font = _hfont()
                c2.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c2.border = BORDER
            col_cursor += n

    for i, (r1, r2, w) in enumerate(columnas):
        ws.column_dimensions[get_column_letter(i + 1)].width = w
    ws.freeze_panes = "A3"
    ws.row_dimensions[1].height = 30
    ws.row_dimensions[2].height = 22


COLUMNAS_RECIBIDAS = [
    ("Autoliquidacion","Ejercicio",10),("","Periodo",8),("Actividad","Tipo",14),
    ("","Grupo o Epigrafe del IAE",22),("Tipo de Factura","",12),("Numero Recepcion","",14),
    ("Fecha Recepcion","",12),("Fecha Expedicion","",12),("Fecha Operacion","",12),
    ("Identificacion de la Factura","Serie",10),("","Numero",14),("","Numero-Final",14),
    ("NIF Expedidor","Tipo",8),("","Codigo Pais",12),("","Identificacion",20),
    ("Nombre Expedidor","",32),("Clave de Operacion","",22),("Total Factura","",14),
    ("Base Imponible","",14),("Tipo de IVA","",10),("Cuota IVA Soportado","",14),
    ("Tipo de Recargo Eq.","",12),("Cuota Recargo Eq.","",14),("IVA Autorepercutido","",12),
    ("Pago (Operacion Criterio de Caja)","Fecha",12),("","Importe",12),
    ("","Medio Utilizado",16),("","Identificacion Medio Utilizado",24),
    ("Tipo Retencion del IRPF","",12),("Importe Retenido del IRPF","",14),
    ("Incluir en 303","",10),("Incluir en 349","",10),
]

COLUMNAS_EMITIDAS = [
    ("Autoliquidacion","Ejercicio",10),("","Periodo",8),("Actividad","Tipo",14),
    ("","Grupo o Epigrafe del IAE",22),("Tipo de Factura","",12),("Concepto de Ingreso","",20),
    ("Ingreso Computable","",14),("Fecha Expedicion","",12),("Fecha Operacion","",12),
    ("Identificacion de la Factura","Serie",10),("","Numero",14),("","Numero-Final",14),
    ("NIF Destinatario","Tipo",8),("","Codigo Pais",12),("","Identificacion",20),
    ("Nombre Destinatario","",32),("Clave de Operacion","",22),("Total Factura","",14),
    ("Base Imponible","",14),("Tipo de IVA","",10),("Cuota IVA Repercutida","",14),
    ("Tipo de Recargo Eq.","",12),("Cuota Recargo Eq.","",14),
    ("Cobro (Operacion Criterio de Caja)","Fecha",12),("","Importe",12),
    ("","Medio Utilizado",16),("","Identificacion Medio Utilizado",24),
    ("Tipo Retencion del IRPF","",12),("Importe Retenido del IRPF","",14),
    ("Incluir en 303","",10),("Incluir en 349","",10),
]

GREEN_RECIBIDAS = {30, 31}
GREEN_EMITIDAS  = {29, 30}


def _row_emitidas(f, ejercicio, actividad, _seq=0):
    ti = f.get("tipo_irpf", 0) if f.get("importe_irpf", 0) > 0 else ""
    ii = f.get("importe_irpf", 0) if f.get("importe_irpf", 0) > 0 else ""
    ej = int(ejercicio) if str(ejercicio).isdigit() else ejercicio
    return [ej, f.get("trimestre","1T"), actividad, "", "F1",
            f.get("concepto",""), f.get("base_imp",0), f.get("fecha",""), "",
            f.get("serie",""), f.get("num_factura",""), "",
            f.get("nif_tipo","02"), "", f.get("nif",""), f.get("nombre",""),
            f.get("clave_op","General 21%"), f.get("total_fact",0),
            f.get("base_imp",0), f.get("tipo_iva",21), f.get("cuota_iva",0),
            "","","","","","", ti, ii, "S", ""]


def _row_recibidas(f, ejercicio, actividad, num_recepcion=0):
    ti = f.get("tipo_irpf", 0) if f.get("importe_irpf", 0) > 0 else ""
    ii = f.get("importe_irpf", 0) if f.get("importe_irpf", 0) > 0 else ""
    ej = int(ejercicio) if str(ejercicio).isdigit() else ejercicio
    nr = num_recepcion if num_recepcion else ""   # Numero de Recepcion secuencial
    return [ej, f.get("trimestre","1T"), actividad, "", "F1",
            nr, "", f.get("fecha",""), "",
            f.get("serie",""), f.get("num_factura",""), "",
            f.get("nif_tipo","02"), "", f.get("nif",""), f.get("nombre",""),
            f.get("clave_op","01"), f.get("total_fact",0),
            f.get("base_imp",0), f.get("tipo_iva",21), f.get("cuota_iva",0),
            "","","","","","","", ti, ii, "S", ""]


def generar_excel(facturas, out_path, modo, ejercicio, actividad, empresa):
    if modo == "emitidas":
        columnas = COLUMNAS_EMITIDAS; green_cols = GREEN_EMITIDAS
        sheet_name = "EXPEDIDAS_INGRESOS"; row_fn = _row_emitidas; sum_cols = [7,18,19,21,29]
    else:
        columnas = COLUMNAS_RECIBIDAS; green_cols = GREEN_RECIBIDAS
        sheet_name = "RECIBIDAS_GASTOS"; row_fn = _row_recibidas; sum_cols = [8,19,20,22,30]

    wb = openpyxl.Workbook()
    ws = wb.active; ws.title = sheet_name
    _write_headers(ws, columnas, green_cols)

    def sort_key(f):
        try: d = datetime.strptime(f.get("fecha","01/01/2000"),"%d/%m/%Y")
        except: d = datetime(2000,1,1)
        try: n = int(f.get("num_factura",0))
        except: n = 0
        return (d, n)

    for ri, f in enumerate(sorted(facturas, key=sort_key)):
        row  = ri + 3
        fill = PatternFill("solid", fgColor=ROW_BLUE) if ri % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
        # Para Recibidas se pasa el numero secuencial; para Emitidas el 4o argumento es ignorado
        fila_vals = row_fn(f, ejercicio, actividad, ri + 1)
        for ci, val in enumerate(fila_vals, 1):
            cell = ws.cell(row, ci, val)
            cell.fill = fill; cell.border = BORDER
            cell.font = Font(name="Calibri", size=9)
            is_num = isinstance(val, (int, float)) and not isinstance(val, bool)
            if is_num:
                cell.alignment = Alignment(horizontal="right", vertical="center")
                if ci in sum_cols: cell.number_format = "#,##0.00"
            elif ci == 16: cell.alignment = Alignment(horizontal="left", vertical="center")
            else: cell.alignment = Alignment(horizontal="center", vertical="center")

    total_row = len(facturas) + 3
    for ci in range(1, len(columnas) + 1):
        c = ws.cell(total_row, ci)
        c.fill = PatternFill("solid", fgColor=TOTAL_FILL)
        c.font = Font(name="Calibri", bold=True, size=9)
        c.border = BORDER
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.cell(total_row, 1).value = "TOTALES"
    for ci in sum_cols:
        cl = get_column_letter(ci)
        c = ws.cell(total_row, ci)
        c.value = f"=SUM({cl}3:{cl}{total_row-1})"
        c.number_format = "#,##0.00"
        c.alignment = Alignment(horizontal="right", vertical="center")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out_path))
    return out_path
