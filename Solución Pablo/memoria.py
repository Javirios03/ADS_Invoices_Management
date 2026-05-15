"""
memoria.py - Base de conocimiento que aprende de las correcciones del usuario.

Almacena en SQLite los datos validados/corregidos por NIF de cliente/proveedor.
Cuando se procesa una factura nueva con un NIF ya conocido, se prerrellena
automaticamente con los datos aprendidos.
"""
import os
import sqlite3
from pathlib import Path
from datetime import datetime

DB_FILE = Path(os.environ.get("APPDATA", Path.home())) / "FacturasApp" / "memoria.db"

CAMPOS_APRENDIBLES = ["nombre", "concepto", "tipo_iva", "tipo_irpf", "nif_tipo", "clave_op"]


def _get_conn() -> sqlite3.Connection:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_FILE))
    conn.row_factory = sqlite3.Row
    return conn


def init():
    """Crea las tablas si no existen."""
    with _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conocimiento (
                nif         TEXT PRIMARY KEY,
                modo        TEXT NOT NULL DEFAULT "emitidas",
                nombre      TEXT DEFAULT "",
                concepto    TEXT DEFAULT "",
                tipo_iva    INTEGER DEFAULT 21,
                tipo_irpf   INTEGER DEFAULT 0,
                nif_tipo    TEXT DEFAULT "02",
                clave_op    TEXT DEFAULT "01",
                veces       INTEGER DEFAULT 1,
                ultima_vez  TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS correcciones (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                nif         TEXT NOT NULL,
                campo       TEXT NOT NULL,
                valor_ia    TEXT,
                valor_final TEXT NOT NULL,
                fecha       TEXT
            )
        """)


def consultar(nif: str) -> dict:
    """Devuelve los datos conocidos para un NIF. Si no existe, devuelve dict vacio."""
    if not nif:
        return {}
    nif = nif.upper().strip()
    with _get_conn() as conn:
        row = conn.execute("SELECT * FROM conocimiento WHERE nif = ?", (nif,)).fetchone()
    return dict(row) if row else {}


def aplicar_memoria(factura: dict) -> dict:
    """
    Enriquece los campos vacios de una factura con datos aprendidos del NIF.
    Solo sobreescribe si el campo esta vacio o contiene el valor generico.
    """
    nif = factura.get("nif", "")
    if not nif:
        return factura
    conocido = consultar(nif)
    if not conocido:
        return factura
    genericos = {"Servicios profesionales", "Asesoria", ""}
    for campo in CAMPOS_APRENDIBLES:
        val_actual = factura.get(campo)
        val_conocido = conocido.get(campo)
        if val_conocido is None:
            continue
        vacio = (val_actual == "" or val_actual is None)
        generico = (campo == "concepto" and val_actual in genericos)
        if vacio or generico:
            factura[campo] = val_conocido
    return factura


def guardar_factura_validada(factura_original: dict, factura_corregida: dict, modo: str = "emitidas"):
    """
    Llama esto al guardar el Excel. Compara original (IA) con corregida (usuario)
    y actualiza la memoria del NIF.
    """
    nif = factura_corregida.get("nif", "").upper().strip()
    if not nif:
        return
    ahora = datetime.now().isoformat(timespec="seconds")
    with _get_conn() as conn:
        for campo in CAMPOS_APRENDIBLES:
            val_ia = str(factura_original.get(campo, ""))
            val_final = str(factura_corregida.get(campo, ""))
            if val_ia != val_final:
                conn.execute(
                    "INSERT INTO correcciones (nif, campo, valor_ia, valor_final, fecha) VALUES (?,?,?,?,?)",
                    (nif, campo, val_ia, val_final, ahora)
                )
        row = conn.execute("SELECT veces FROM conocimiento WHERE nif = ?", (nif,)).fetchone()
        if row:
            conn.execute(
                "UPDATE conocimiento SET nombre=?,concepto=?,tipo_iva=?,tipo_irpf=?,"
                "nif_tipo=?,clave_op=?,veces=?,ultima_vez=?,modo=? WHERE nif=?",
                (
                    factura_corregida.get("nombre", ""),
                    factura_corregida.get("concepto", ""),
                    factura_corregida.get("tipo_iva", 21),
                    factura_corregida.get("tipo_irpf", 0),
                    factura_corregida.get("nif_tipo", "02"),
                    factura_corregida.get("clave_op", "01"),
                    row["veces"] + 1, ahora, modo, nif
                )
            )
        else:
            conn.execute(
                "INSERT INTO conocimiento (nif,modo,nombre,concepto,tipo_iva,tipo_irpf,nif_tipo,clave_op,veces,ultima_vez)"
                " VALUES (?,?,?,?,?,?,?,?,1,?)",
                (
                    nif, modo,
                    factura_corregida.get("nombre", ""),
                    factura_corregida.get("concepto", ""),
                    factura_corregida.get("tipo_iva", 21),
                    factura_corregida.get("tipo_irpf", 0),
                    factura_corregida.get("nif_tipo", "02"),
                    factura_corregida.get("clave_op", "01"),
                    ahora
                )
            )


def guardar_lote_validado(originales: list, corregidos: list, modo: str = "emitidas"):
    """Guarda la memoria de todos los pares original/corregido de un lote.
    Empareja por NIF; si no hay match usa el original por posicion."""
    orig_by_nif = {o.get("nif", "").upper().strip(): o for o in originales if o.get("nif")}
    for corr in corregidos:
        nif = corr.get("nif", "").upper().strip()
        orig = orig_by_nif.get(nif, corr)   # fallback: usar el propio corregido como original
        try:
            guardar_factura_validada(orig, corr, modo)
        except Exception:
            pass


def listar_conocidos() -> list:
    """Devuelve todos los NIFs conocidos con sus datos."""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT nif, nombre, veces, ultima_vez FROM conocimiento ORDER BY veces DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def olvidar(nif: str):
    """Elimina el conocimiento sobre un NIF."""
    nif = nif.upper().strip()
    with _get_conn() as conn:
        conn.execute("DELETE FROM conocimiento WHERE nif = ?", (nif,))
        conn.execute("DELETE FROM correcciones WHERE nif = ?", (nif,))


# Inicializar al importar
init()

def actualizar_campo(nif: str, campo: str, valor):
    """Actualiza un campo concreto de un NIF en la memoria."""
    if campo not in CAMPOS_APRENDIBLES:
        return
    nif = nif.upper().strip()
    with _get_conn() as conn:
        conn.execute(
            "UPDATE conocimiento SET " + campo + "=? WHERE nif=?",
            (valor, nif)
        )
