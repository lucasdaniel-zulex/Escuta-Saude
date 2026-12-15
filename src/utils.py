import re
import math
import unicodedata
import pandas as pd

def normalizar_texto(texto: str) -> str:
    if pd.isna(texto):
        return ""
    texto_norm = unicodedata.normalize("NFKD", str(texto))
    texto_ascii = texto_norm.encode("ASCII", "ignore").decode("utf-8")
    return re.sub(r"\s+", " ", texto_ascii).strip().upper()

def normalizar_coluna(col: str) -> str:
    col_norm = unicodedata.normalize("NFKD", str(col)).encode("ASCII", "ignore").decode("utf-8")
    return re.sub(r"[^a-zA-Z0-9]+", "_", col_norm.lower()).strip("_")

def detectar_encoding(caminho_arquivo: str) -> str:
    for enc in ("utf-8-sig", "latin1", "cp1252"):
        try:
            with open(caminho_arquivo, "r", encoding=enc) as f:
                f.read(4096)
            return enc
        except UnicodeDecodeError:
            continue
    return "latin1"

def haversine_metros(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    raio_terra_m = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * raio_terra_m * math.atan2(math.sqrt(a), math.sqrt(1 - a))
