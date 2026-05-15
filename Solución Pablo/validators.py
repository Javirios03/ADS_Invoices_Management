import re

_LETRAS = "TRWAGMYFPDXBNJZSQVHLCKE"

def validar_nif(nif: str) -> tuple:
    if not nif:
        return False, "DESCONOCIDO", "NIF vacio"
    nif = nif.upper().strip().replace("-","").replace(" ","")
    if nif.startswith("ES"):
        nif = nif[2:]
    if len(nif) < 8 or len(nif) > 9:
        return False, "DESCONOCIDO", "Longitud incorrecta"
    if nif[0] in "XYZ":
        return _nie(nif)
    if nif[0].isalpha():
        return _cif(nif)
    return _nif(nif)

def _nif(nif):
    if not re.match(r"^\d{8}[A-Z]$", nif):
        return False, "NIF", "Formato invalido (8 digitos + letra)"
    ok = _LETRAS[int(nif[:8]) % 23] == nif[8]
    return (True, "NIF", "NIF valido") if ok else (False, "NIF", "Letra incorrecta (esperada: " + _LETRAS[int(nif[:8]) % 23] + ")")

def _nie(nie):
    if not re.match(r"^[XYZ]\d{7}[A-Z]$", nie):
        return False, "NIE", "Formato invalido (X/Y/Z + 7 digitos + letra)"
    n = int({"X":"0","Y":"1","Z":"2"}[nie[0]] + nie[1:8])
    ok = _LETRAS[n % 23] == nie[8]
    return (True, "NIE", "NIE valido") if ok else (False, "NIE", "Letra incorrecta")

def _cif(cif):
    if not re.match(r"^[ABCDEFGHJKLMNPQRSUVW]\d{7}[0-9A-J]$", cif):
        return False, "CIF", "Formato invalido"
    d = [int(c) for c in cif[1:8]]
    sp = sum(d[1::2])
    si = sum((x*2 if x*2 < 10 else x*2-9) for x in d[0::2])
    ctrl = (10 - (sp + si) % 10) % 10
    cl = "JABCDEFGHI"[ctrl]
    u = cif[-1]
    if cif[0] in "KLMNPQRSVW":
        ok = u == cl
    elif cif[0] in "ABEH":
        ok = u == str(ctrl)
    else:
        ok = u in (str(ctrl), cl)
    return (True, "CIF", "CIF valido") if ok else (False, "CIF", "Digito/letra de control incorrecta")

def color_nif(nif: str) -> str:
    if not nif:
        return "gray"
    ok, _, _ = validar_nif(nif)
    return "green" if ok else "red"