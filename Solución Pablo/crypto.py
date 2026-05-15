import os, base64, hashlib

def _derivar_clave() -> bytes:
    usuario = os.environ.get("USERNAME", os.environ.get("USER", "facturas_app"))
    salt = b"FacturasApp_salt_2026"
    material = (usuario + "_FacturasApp_v1").encode("utf-8")
    digest = hashlib.pbkdf2_hmac("sha256", material, salt, iterations=100000, dklen=32)
    return base64.urlsafe_b64encode(digest)

def cifrar(texto: str) -> str:
    if not texto:
        return ""
    try:
        from cryptography.fernet import Fernet
        return Fernet(_derivar_clave()).encrypt(texto.encode("utf-8")).decode("utf-8")
    except ImportError:
        return texto

def descifrar(cifrado: str) -> str:
    if not cifrado:
        return ""
    try:
        from cryptography.fernet import Fernet
        return Fernet(_derivar_clave()).decrypt(cifrado.encode("utf-8")).decode("utf-8")
    except Exception:
        return cifrado

def es_cifrado(valor: str) -> bool:
    return bool(valor) and valor.startswith("gAAAAA")