"""
file_ops.py — Gestión de carpetas y movimiento de archivos
"""
import re
import shutil
from pathlib import Path
from datetime import datetime

EXTENSIONES = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".xml"}


def carpeta_empresa(root: Path, empresa: str, ejercicio: str, tipo: str) -> Path:
    return root / empresa / ejercicio / f"{tipo} {ejercicio}"


def crear_estructura(root: Path, empresa: str, ejercicio: str):
    for tipo in ("Recibidas", "Emitidas"):
        base = carpeta_empresa(root, empresa, ejercicio, tipo)
        for sub in (f"1 {tipo}", "2 Correctas", "3 Contabilizadas", "4 Rechazadas"):
            (base / sub).mkdir(parents=True, exist_ok=True)


def listar_facturas(carpeta: Path) -> list:
    if not carpeta.exists():
        return []
    return sorted(
        [f for f in carpeta.iterdir() if f.suffix.lower() in EXTENSIONES],
        key=lambda f: _sort_num(f.name)
    )


def _sort_num(nombre: str) -> tuple:
    nums = re.findall(r"\d+", nombre)
    return (int(nums[-1]),) if nums else (9999,)


def nombre_contabilizada(f_data: dict) -> str:
    try:
        d = datetime.strptime(f_data.get("fecha", "01/01/2000"), "%d/%m/%Y")
        prefix = d.strftime("%Y-%m-%d")
    except Exception:
        prefix = "0000-00-00"
    num        = str(f_data.get("num_factura", "000")).zfill(3)
    nombre_raw = f_data.get("nombre", "desconocido")
    nombre_clean = re.sub(r'[\\/*?:"<>|]', "", nombre_raw).strip()[:40]
    ext = Path(f_data.get("fname", "x.pdf")).suffix
    return f"{prefix}_F{num}_{nombre_clean}{ext}"


def procesar_archivos(facturas_ok, facturas_err, carpeta_origen, base_tipo, tipo):
    correctas      = base_tipo / "2 Correctas"
    contabilizadas = base_tipo / "3 Contabilizadas"
    rechazadas     = base_tipo / "4 Rechazadas"
    # Crear carpetas destino si no existen
    for carpeta in (correctas, contabilizadas, rechazadas):
        carpeta.mkdir(parents=True, exist_ok=True)
    movidos, errores_mov = [], []

    for f in facturas_ok:
        # Preferir fpath (ruta completa guardada al extraer) sobre carpeta_origen/fname
        fpath_str = f.get("fpath", "")
        src = Path(fpath_str) if fpath_str and Path(fpath_str).exists() else carpeta_origen / f["fname"]
        if not src.exists():
            errores_mov.append("No encontrado: " + f["fname"]); continue
        try:
            shutil.copy2(str(src), str(correctas / src.name))
            nombre_cnt = nombre_contabilizada(f)
            shutil.copy2(str(src), str(contabilizadas / nombre_cnt))
            try: src.unlink()
            except PermissionError: pass
            movidos.append({"original": f["fname"], "contabilizada": nombre_cnt})
        except Exception as e:
            errores_mov.append(f["fname"] + ": " + str(e))

    for f in facturas_err:
        fpath_str = f.get("fpath", "")
        src = Path(fpath_str) if fpath_str and Path(fpath_str).exists() else carpeta_origen / f.get("fname", "")
        if src.exists():
            try:
                shutil.copy2(str(src), str(rechazadas / src.name))
                try: src.unlink()
                except PermissionError: pass
            except Exception as e:
                errores_mov.append("Rechazada " + src.name + ": " + str(e))

    return {"movidos": movidos, "errores": errores_mov}


def get_empresas(root: Path) -> list:
    if not root.exists(): return []
    return sorted([d.name for d in root.iterdir() if d.is_dir()])


def get_ejercicios(root: Path, empresa: str) -> list:
    base = root / empresa
    if not base.exists(): return []
    return sorted([d.name for d in base.iterdir() if d.is_dir() and d.name.isdigit()], reverse=True)
