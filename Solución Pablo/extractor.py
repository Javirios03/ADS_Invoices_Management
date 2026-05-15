"""
extractor.py - Extraccion de datos fiscales desde PDF e imagen.
Soporta: Anthropic, OpenAI, Google Gemini, y cualquier endpoint compatible con OpenAI.
"""
import re
import base64
from pathlib import Path
from datetime import datetime

try:
    import pdfplumber
    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


def parse_amount(s) -> float:
    if not s:
        return 0.0
    s = str(s).strip().replace("EUR", "").replace("$", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def normalizar_nif(nif: str) -> str:
    nif = nif.upper().strip().replace("-", "").replace(" ", "")
    if nif.startswith("ES"):
        nif = nif[2:]
    return nif


def detectar_trimestre(mes: int) -> str:
    if mes <= 3:
        return "1T"
    elif mes <= 6:
        return "2T"
    elif mes <= 9:
        return "3T"
    return "4T"


def _extraer_texto_pdf(path: Path) -> str:
    if not HAS_PDFPLUMBER:
        return ""
    with pdfplumber.open(str(path)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def _parsear_texto_factura(texto: str, modo: str = "emitidas") -> dict:
    result = {
        "num_factura": "", "fecha": "", "trimestre": "",
        "nif_tipo": "02", "nif": "", "nombre": "",
        "concepto": "Servicios profesionales", "base_imp": 0.0,
        "tipo_iva": 21, "cuota_iva": 0.0,
        "total_fact": 0.0, "tipo_irpf": 0, "importe_irpf": 0.0,
        "serie": "", "clave_op": "01", "error": None,
    }
    m = re.search(r"FACTURA\s+N[o]?\s*[:\.]?\s*(\S+)", texto, re.IGNORECASE)
    if m:
        result["num_factura"] = m.group(1)
    m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(20\d{2})", texto)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        result["fecha"] = f"{d:02d}/{mo:02d}/{y}"
        result["trimestre"] = detectar_trimestre(mo)
    else:
        result["fecha"] = datetime.now().strftime("%d/%m/%Y")
        result["trimestre"] = detectar_trimestre(datetime.now().month)
    nif_matches = re.findall(r"(?:DNI|CIF|NIF)\s*[:/]?\s*([A-Z0-9]{8,9})", texto, re.IGNORECASE)
    nif_dest = nif_matches[1] if (modo == "emitidas" and len(nif_matches) > 1) else (nif_matches[0] if nif_matches else "")
    result["nif"] = normalizar_nif(nif_dest)
    m = re.search(r"(?:Nombre|Razon social|Cliente)\s*[:/]\s*(.+)", texto, re.IGNORECASE)
    if m:
        result["nombre"] = m.group(1).strip()[:80]
    totals = re.findall(r"(?:BASE|TOTAL\s+IMPONIBLE)\s*[:\.]?\s*([\d.,]+)", texto, re.IGNORECASE)
    if totals:
        result["base_imp"] = parse_amount(totals[0])
    m = re.search(r"TOTAL\s+(?:FACTURA|A\s+PAGAR)?\s*[:\.]?\s*([\d.,]+)", texto, re.IGNORECASE)
    if m:
        result["total_fact"] = parse_amount(m.group(1))
    m = re.search(r"IVA\s+(\d+)\s*%\s*[:\.]?\s*([\d.,]+)", texto, re.IGNORECASE)
    if m:
        result["tipo_iva"] = int(m.group(1))
        result["cuota_iva"] = parse_amount(m.group(2))
    m = re.search(r"IRPF\s+(\d+)\s*%\s*[:\.]?\s*([\d.,]+)", texto, re.IGNORECASE)
    if m:
        result["tipo_irpf"] = int(m.group(1))
        result["importe_irpf"] = parse_amount(m.group(2))
    return result


def _imagen_a_base64(path: Path) -> tuple:
    with open(str(path), "rb") as f:
        data = base64.standard_b64encode(f.read()).decode("utf-8")
    ext = path.suffix.lower().lstrip(".")
    mt = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(ext, "image/jpeg")
    return data, mt


def _prompt_fiscal(modo: str, nif_empresa: str = "", nombre_empresa: str = "") -> str:
    tipo  = "emitida"   if modo == "emitidas"  else "recibida"
    parte = "destinatario (cliente)" if modo == "emitidas" else "emisor (proveedor)"
    if modo == "recibidas":
        rol_propio = "RECEPTOR (quien recibe la factura)"
        rol_contra = "EMISOR (proveedor/vendedor)"
    else:
        rol_propio = "EMISOR (quien emite la factura)"
        rol_contra = "DESTINATARIO (cliente/comprador)"
    nota = ""
    if nif_empresa:
        nota += ("- CRITICO: El NIF " + nif_empresa + " pertenece al " + rol_propio + ". "
                 "El campo nif debe contener el NIF del " + rol_contra + ", NUNCA el " + nif_empresa + ".\n")
    if nombre_empresa:
        nota += ("- CRITICO: '" + nombre_empresa + "' es el nombre del " + rol_propio + ". "
                 "El campo nombre debe contener el nombre del " + rol_contra + ", NUNCA '" + nombre_empresa + "'.\n")
    return (
        "Eres un experto en fiscalidad espanola. Extrae los datos de esta factura " + tipo + ".\n"
        "Devuelve SOLO un objeto JSON con estos campos exactos (sin texto adicional, sin markdown):\n"
        '{"num_factura":"","fecha":"DD/MM/AAAA","nif":"","nombre":"","concepto":"",'
        '"base_imp":0.00,"tipo_iva":0,"cuota_iva":0.00,"total_fact":0.00,'
        '"tipo_irpf":0,"importe_irpf":0.00,"serie":""}\n\n'
        "REGLAS OBLIGATORIAS:\n"
        "- fecha: formato DD/MM/AAAA. Busca '12/03/2026', '12-03-2026', '12 de marzo de 2026', etc.\n"
        "- nif: NIF/CIF/NIE del " + parte + ". Sin espacios ni guiones. Ej: 'B12345678', '12345678Z'\n"
        + nota +
        "- nombre: razon social o nombre completo del " + parte + "\n"
        "- base_imp: importe SIN IVA. Busca 'Base Imponible', 'BI', 'Subtotal', 'Neto'\n"
        "- tipo_iva: PORCENTAJE de IVA (21, 10, 4 o 0). NO el importe.\n"
        "- cuota_iva: importe del IVA en euros. Busca 'Cuota IVA', 'IVA', 'I.V.A.'\n"
        "- total_fact: importe TOTAL. Busca 'Total Factura', 'Total a Pagar', 'TOTAL', 'Importe Total'\n"
        "- tipo_irpf: porcentaje IRPF (15, 7, etc.) si aparece; sino 0\n"
        "- importe_irpf: importe retenido en euros; sino 0\n"
        "- num_factura: puede ser 'F-2026-001', '2026/001', 'A001', etc.\n"
        "- serie: prefijo alfabetico del numero de factura si lo tiene; sino ''\n"
        "- Si un dato NO aparece claramente en el documento, pon '' o 0. NUNCA inventes datos.\n"
        "- Si hay varios tipos de IVA, usa el principal (mayor base imponible).\n"
    )


def _prompt_fiscal_texto(modo: str, nif_empresa: str = "", nombre_empresa: str = "") -> str:
    """Prompt para extraccion a partir de texto OCR (sin imagen)."""
    tipo  = "emitida"   if modo == "emitidas"  else "recibida"
    parte = "destinatario (cliente)" if modo == "emitidas" else "emisor (proveedor)"
    if modo == "recibidas":
        rol_propio = "RECEPTOR (quien recibe la factura)"
        rol_contra = "EMISOR (proveedor/vendedor)"
    else:
        rol_propio = "EMISOR (quien emite la factura)"
        rol_contra = "DESTINATARIO (cliente/comprador)"
    nota = ""
    if nif_empresa:
        nota += ("- CRITICO: El NIF " + nif_empresa + " pertenece al " + rol_propio + ". "
                 "El campo nif debe contener el NIF del " + rol_contra + ", NUNCA el " + nif_empresa + ".\n")
    if nombre_empresa:
        nota += ("- CRITICO: '" + nombre_empresa + "' es el nombre del " + rol_propio + ". "
                 "El campo nombre debe contener el nombre del " + rol_contra + ", NUNCA '" + nombre_empresa + "'.\n")
    return (
        "Eres un experto en fiscalidad espanola. El siguiente texto proviene de una factura "
        + tipo + " extraida por OCR (puede tener errores tipograficos menores).\n"
        "Extrae los datos fiscales y devuelve SOLO un objeto JSON (sin texto adicional, sin markdown):\n"
        '{"num_factura":"","fecha":"DD/MM/AAAA","nif":"","nombre":"","concepto":"",'
        '"base_imp":0.00,"tipo_iva":0,"cuota_iva":0.00,"total_fact":0.00,'
        '"tipo_irpf":0,"importe_irpf":0.00,"serie":""}\n\n'
        "REGLAS OBLIGATORIAS:\n"
        "- fecha: formato DD/MM/AAAA. Admite '12/03/2026', '12-03-2026', '12 de marzo de 2026'\n"
        "- nif: NIF/CIF/NIE del " + parte + ". Sin espacios ni guiones. Ej: 'B12345678', '12345678Z'\n"
        + nota +
        "- nombre: razon social o nombre del " + parte + "\n"
        "- base_imp: importe SIN IVA. Busca 'Base Imponible', 'BI', 'Subtotal', 'Neto'\n"
        "- tipo_iva: PORCENTAJE (21, 10, 4 o 0), NO el importe en euros\n"
        "- cuota_iva: importe del IVA en euros\n"
        "- total_fact: importe TOTAL final. Busca 'Total Factura', 'Total a Pagar', 'TOTAL'\n"
        "- tipo_irpf: porcentaje IRPF si aparece; sino 0\n"
        "- importe_irpf: importe de la retencion en euros; sino 0\n"
        "- Si un dato NO esta claramente en el texto, pon '' o 0. NUNCA inventes ni calcules datos.\n"
        "- OCR puede confundir '1' con 'l', '0' con 'O', comas con puntos: interpreta con sentido comun.\n\n"
        "TEXTO DE LA FACTURA:\n"
    )


def _parsear_respuesta_ia(text: str) -> dict:
    import json
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise ValueError("Respuesta IA no parseable: " + text[:200])
    return json.loads(m.group())


def _llamar_anthropic(b64: str, mt: str, prompt: str, api_key: str, modelo: str) -> str:
    import requests as req
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": modelo,
        "max_tokens": 512,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}},
            {"type": "text", "text": prompt},
        ]}],
    }
    resp = req.post("https://api.anthropic.com/v1/messages", json=body, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()["content"][0]["text"].strip()


def _llamar_openai(b64: str, mt: str, prompt: str, api_key: str, modelo: str, base_url: str = "") -> str:
    import requests as req
    url = (base_url.rstrip("/") + "/chat/completions") if base_url else "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": "Bearer " + api_key, "Content-Type": "application/json"}
    body = {
        "model": modelo,
        "max_tokens": 512,
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:" + mt + ";base64," + b64}},
            {"type": "text", "text": prompt},
        ]}],
    }
    resp = req.post(url, json=body, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def _llamar_google(b64: str, mt: str, prompt: str, api_key: str, modelo: str) -> str:
    import requests as req
    modelo_id = modelo.replace("models/", "")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + modelo_id + ":generateContent?key=" + api_key
    )
    body = {"contents": [{"parts": [
        {"inline_data": {"mime_type": mt, "data": b64}},
        {"text": prompt},
    ]}]}
    resp = req.post(url, json=body, timeout=30)
    resp.raise_for_status()
    return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()


def _extraer_con_ia(path: Path, api_key: str, modelo: str, modo: str = "emitidas",
                    provider: str = "anthropic", api_base_url: str = "",
                    nif_empresa: str = "", nombre_empresa: str = "") -> dict:
    prompt = _prompt_fiscal(modo, nif_empresa, nombre_empresa)
    b64, mt = _imagen_a_base64(path)
    prv = (provider or "anthropic").lower()

    if prv == "anthropic":
        text = _llamar_anthropic(b64, mt, prompt, api_key, modelo or "claude-opus-4-6")
    elif prv == "google":
        text = _llamar_google(b64, mt, prompt, api_key, modelo or "gemini-1.5-flash")
    else:
        text = _llamar_openai(b64, mt, prompt, api_key, modelo or "gpt-4o", api_base_url)

    data = _parsear_respuesta_ia(text)
    result = {
        "num_factura":  str(data.get("num_factura", "")),
        "fecha":        str(data.get("fecha", "")),
        "trimestre":    "",
        "nif_tipo":     "02",
        "nif":          normalizar_nif(str(data.get("nif", ""))),
        "nombre":       str(data.get("nombre", ""))[:80],
        "concepto":     str(data.get("concepto", ""))[:80],
        "base_imp":     parse_amount(data.get("base_imp", 0)),
        "tipo_iva":     int(data.get("tipo_iva", 0) or 0),
        "cuota_iva":    parse_amount(data.get("cuota_iva", 0)),
        "total_fact":   parse_amount(data.get("total_fact", 0)),
        "tipo_irpf":    int(data.get("tipo_irpf", 0) or 0),
        "importe_irpf": parse_amount(data.get("importe_irpf", 0)),
        "serie":        str(data.get("serie", "")),
        "clave_op":     "01",
        "error":        None,
    }
    m2 = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", result["fecha"])
    result["trimestre"] = detectar_trimestre(int(m2.group(2))) if m2 else ""
    return result


def _limpiar_texto_ocr(texto: str) -> str:
    """Normaliza texto OCR: elimina lineas en blanco excesivas y caracteres raros."""
    lineas = texto.splitlines()
    limpias = []
    blancos = 0
    for l in lineas:
        l = l.strip()
        if not l:
            blancos += 1
            if blancos <= 1:
                limpias.append("")
        else:
            blancos = 0
            limpias.append(l)
    return "\n".join(limpias)


def _llamar_anthropic_texto(texto: str, prompt: str, api_key: str, modelo: str) -> str:
    import requests as req
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    mensaje = prompt + texto[:9000]
    body = {
        "model": modelo,
        "max_tokens": 600,
        "messages": [{"role": "user", "content": mensaje}],
    }
    resp = req.post("https://api.anthropic.com/v1/messages", json=body, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()["content"][0]["text"].strip()


def _llamar_openai_texto(texto: str, prompt: str, api_key: str, modelo: str, base_url: str = "") -> str:
    import requests as req
    url = (base_url.rstrip("/") + "/chat/completions") if base_url else "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": "Bearer " + api_key, "Content-Type": "application/json"}
    mensaje = prompt + texto[:9000]
    body = {
        "model": modelo,
        "max_tokens": 600,
        "messages": [{"role": "user", "content": mensaje}],
    }
    resp = req.post(url, json=body, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def _llamar_google_texto(texto: str, prompt: str, api_key: str, modelo: str) -> str:
    import requests as req
    modelo_id = modelo.replace("models/", "")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + modelo_id + ":generateContent?key=" + api_key
    )
    mensaje = prompt + texto[:9000]
    body = {"contents": [{"parts": [{"text": mensaje}]}]}
    resp = req.post(url, json=body, timeout=30)
    resp.raise_for_status()
    return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()


def _extraer_con_ia_texto(texto: str, api_key: str, modelo: str, modo: str = "emitidas",
                          provider: str = "anthropic", api_base_url: str = "",
                          nif_empresa: str = "", nombre_empresa: str = "") -> dict:
    """Extrae datos fiscales enviando el TEXTO a la IA (mejor que regex para OCR)."""
    prompt = _prompt_fiscal_texto(modo, nif_empresa, nombre_empresa)
    texto_limpio = _limpiar_texto_ocr(texto)
    prv = (provider or "anthropic").lower()

    if prv == "anthropic":
        text = _llamar_anthropic_texto(texto_limpio, prompt, api_key, modelo or "claude-opus-4-6")
    elif prv == "google":
        text = _llamar_google_texto(texto_limpio, prompt, api_key, modelo or "gemini-1.5-flash")
    else:
        text = _llamar_openai_texto(texto_limpio, prompt, api_key, modelo or "gpt-4o", api_base_url)

    data = _parsear_respuesta_ia(text)
    result = {
        "num_factura":  str(data.get("num_factura", "")),
        "fecha":        str(data.get("fecha", "")),
        "trimestre":    "",
        "nif_tipo":     "02",
        "nif":          normalizar_nif(str(data.get("nif", ""))),
        "nombre":       str(data.get("nombre", ""))[:80],
        "concepto":     str(data.get("concepto", ""))[:80],
        "base_imp":     parse_amount(data.get("base_imp", 0)),
        "tipo_iva":     int(data.get("tipo_iva", 0) or 0),
        "cuota_iva":    parse_amount(data.get("cuota_iva", 0)),
        "total_fact":   parse_amount(data.get("total_fact", 0)),
        "tipo_irpf":    int(data.get("tipo_irpf", 0) or 0),
        "importe_irpf": parse_amount(data.get("importe_irpf", 0)),
        "serie":        str(data.get("serie", "")),
        "clave_op":     "01",
        "error":        None,
    }
    # trimestre se calculara en tab_procesar segun el selector del usuario
    m2 = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", result["fecha"])
    result["trimestre"] = detectar_trimestre(int(m2.group(2))) if m2 else ""
    return result


EXTENSIONES_PDF = {".pdf"}
EXTENSIONES_IMG = {".jpg", ".jpeg", ".png", ".webp"}
EXTENSIONES_XML = {".xml"}


def _extraer_facturae_xml(path: Path) -> dict:
    """Extrae datos de una factura en formato FacturaE (XML oficial espanol)."""
    import xml.etree.ElementTree as ET
    result = {
        "num_factura": "", "fecha": "", "trimestre": "",
        "nif_tipo": "02", "nif": "", "nombre": "",
        "concepto": "", "base_imp": 0.0,
        "tipo_iva": 0, "cuota_iva": 0.0,
        "total_fact": 0.0, "tipo_irpf": 0, "importe_irpf": 0.0,
        "serie": "", "clave_op": "01", "error": None,
    }
    tree = ET.parse(str(path))
    root_el = tree.getroot()
    # Eliminar namespace para simplificar busqueda
    for elem in root_el.iter():
        if "}" in elem.tag:
            elem.tag = elem.tag.split("}")[1]

    inv = root_el.find(".//Invoice")
    if inv is None:
        result["error"] = "XML no reconocido como FacturaE"
        return result

    serie = inv.findtext("InvoiceHeader/InvoiceSeriesCode") or ""
    num   = inv.findtext("InvoiceHeader/InvoiceNumber") or ""
    result["serie"]       = serie
    result["num_factura"] = (serie + "-" + num).strip("-") if num else ""

    fecha_raw = inv.findtext("InvoiceIssueData/IssueDate") or ""
    if re.match(r"\d{4}-\d{2}-\d{2}", fecha_raw):
        y, mo, d = fecha_raw[:10].split("-")
        result["fecha"]      = d + "/" + mo + "/" + y
        result["trimestre"]  = detectar_trimestre(int(mo))

    result["nif"]    = normalizar_nif(root_el.findtext(".//Buyer//TaxIdentificationNumber") or "")
    result["nombre"] = (root_el.findtext(".//Buyer//CorporateName") or
                        root_el.findtext(".//Buyer//Name") or "")[:80]

    totales = inv.find(".//InvoiceTotals")
    if totales is not None:
        result["base_imp"]    = parse_amount(totales.findtext("TotalGrossAmountBeforeTaxes") or "0")
        result["total_fact"]  = parse_amount(totales.findtext("InvoiceTotal") or "0")
        result["cuota_iva"]   = parse_amount(totales.findtext("TotalTaxOutputs") or "0")

    tasa = inv.findtext(".//TaxRate")
    if tasa:
        try:
            result["tipo_iva"] = int(float(tasa))
        except ValueError:
            pass

    concepto = inv.findtext(".//ItemDescription") or ""
    if concepto:
        result["concepto"] = concepto[:80]

    return result


def extraer_factura(path: Path, modo: str = "emitidas", api_key: str = "", modelo: str = "",
                    provider: str = "anthropic", api_base_url: str = "",
                    nif_empresa: str = "", nombre_empresa: str = "") -> dict:
    path = Path(path)
    ext = path.suffix.lower()
    result = {"fname": path.name, "fpath": str(path), "error": None}
    try:
        if ext in EXTENSIONES_XML:
            datos = _extraer_facturae_xml(path)
        elif ext in EXTENSIONES_PDF and HAS_PDFPLUMBER:
            texto = _extraer_texto_pdf(path)
            if texto.strip() and api_key:
                datos = _extraer_con_ia_texto(texto, api_key, modelo, modo, provider, api_base_url, nif_empresa, nombre_empresa)
            elif texto.strip():
                datos = _parsear_texto_factura(texto, modo)
            elif api_key:
                datos = _extraer_con_ia(path, api_key, modelo, modo, provider, api_base_url, nif_empresa, nombre_empresa)
            else:
                result["error"] = "PDF sin texto extraible y sin API key configurada"
                return result
        elif ext in EXTENSIONES_IMG and api_key:
            datos = _extraer_con_ia(path, api_key, modelo, modo, provider, api_base_url, nif_empresa, nombre_empresa)
        elif ext in EXTENSIONES_IMG:
            result["error"] = "Imagen requiere API key configurada"
            return result
        else:
            result["error"] = "Formato no soportado: " + ext
            return result
        result.update(datos)
    except Exception as e:
        result["error"] = str(e)
    return result


def extraer_lote(archivos: list, modo: str, api_key: str = "", modelo: str = "",
                 provider: str = "anthropic", api_base_url: str = "",
                 callback=None, nif_empresa: str = "", nombre_empresa: str = "") -> tuple:
    ok, err = [], []
    total = len(archivos)
    for i, f in enumerate(archivos):
        if callback:
            callback(i, total, Path(f).name)
        datos = extraer_factura(Path(f), modo, api_key, modelo, provider, api_base_url, nif_empresa, nombre_empresa)
        (err if datos.get("error") else ok).append(datos)
    return ok, err
