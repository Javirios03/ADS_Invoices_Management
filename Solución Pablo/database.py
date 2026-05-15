"""
database.py — Historial de lotes procesados (SQLite)
"""
import sqlite3
import json
import os
from pathlib import Path
from datetime import datetime

DB_FILE = Path(os.environ.get("APPDATA", Path.home())) / "FacturasApp" / "historial.db"


def _connect():
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_FILE))
    conn.row_factory = sqlite3.Row
    return conn


def init():
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS lotes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                empresa TEXT NOT NULL,
                nif TEXT,
                ejercicio TEXT NOT NULL,
                tipo TEXT NOT NULL,
                num_facturas INTEGER,
                num_errores INTEGER DEFAULT 0,
                base_total REAL,
                iva_total REAL,
                total_fact REAL,
                irpf_total REAL,
                excel_path TEXT,
                log_path TEXT,
                facturas_json TEXT
            )
        """)
        conn.commit()


def guardar_lote(empresa, nif, ejercicio, tipo, facturas, excel_path, log_path, errores=0):
    base_total = sum(f.get("base_imp", 0) for f in facturas)
    iva_total  = sum(f.get("cuota_iva", 0) for f in facturas)
    total_fact = sum(f.get("total_fact", 0) for f in facturas)
    irpf_total = sum(f.get("importe_irpf", 0) for f in facturas)
    with _connect() as conn:
        conn.execute("""
            INSERT INTO lotes
            (fecha, empresa, nif, ejercicio, tipo, num_facturas, num_errores,
             base_total, iva_total, total_fact, irpf_total, excel_path, log_path, facturas_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            empresa, nif, ejercicio, tipo,
            len(facturas), errores,
            round(base_total, 2), round(iva_total, 2),
            round(total_fact, 2), round(irpf_total, 2),
            str(excel_path), str(log_path),
            json.dumps(facturas, ensure_ascii=False)
        ))
        conn.commit()


def get_lotes(limit=200):
    init()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM lotes ORDER BY fecha DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_lote_facturas(lote_id):
    with _connect() as conn:
        row = conn.execute("SELECT facturas_json FROM lotes WHERE id=?", (lote_id,)).fetchone()
    if row and row["facturas_json"]:
        return json.loads(row["facturas_json"])
    return []


def get_stats():
    init()
    with _connect() as conn:
        total       = conn.execute("SELECT COUNT(*) as n, SUM(base_total) as base, SUM(iva_total) as iva FROM lotes").fetchone()
        por_empresa = conn.execute("SELECT empresa, SUM(num_facturas) as n, SUM(base_total) as base FROM lotes GROUP BY empresa ORDER BY base DESC").fetchall()
        por_tipo    = conn.execute("SELECT tipo, SUM(num_facturas) as n, SUM(base_total) as base FROM lotes GROUP BY tipo").fetchall()
        por_ejercicio = conn.execute("SELECT ejercicio, tipo, SUM(base_total) as base, SUM(iva_total) as iva FROM lotes GROUP BY ejercicio, tipo ORDER BY ejercicio").fetchall()
    return {
        "total":        dict(total) if total else {},
        "por_empresa":  [dict(r) for r in por_empresa],
        "por_tipo":     [dict(r) for r in por_tipo],
        "por_ejercicio":[dict(r) for r in por_ejercicio],
    }


def eliminar_lote(lote_id):
    with _connect() as conn:
        conn.execute("DELETE FROM lotes WHERE id=?", (lote_id,))
        conn.commit()


init()
