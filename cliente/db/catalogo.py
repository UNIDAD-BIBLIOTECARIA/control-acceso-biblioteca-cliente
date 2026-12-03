"""Caché local del catálogo de facultades y carreras (ver core/catalogo.py).

Una sola fila: el último catálogo que entregó el servidor y cuándo se guardó.
No tiene datos personales, así que no se cifra."""
import json
import time

from core.catalogo import es_catalogo_valido

from db.connection import conexion


def guardar_catalogo(catalogo: dict[str, list[str]], guardado_en: float | None = None):
    if not es_catalogo_valido(catalogo):
        raise ValueError("catálogo con formato inválido")
    with conexion() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO catalogo_cache (id, datos, guardado_en) VALUES (1, ?, ?)",
            (json.dumps(catalogo, ensure_ascii=False), time.time() if guardado_en is None else guardado_en),
        )


def obtener_catalogo() -> tuple[dict[str, list[str]], float] | None:
    """(catálogo, cuándo se guardó en epoch), o None si nunca se descargó o lo guardado no es
    un catálogo válido."""
    with conexion() as conn:
        row = conn.execute("SELECT datos, guardado_en FROM catalogo_cache WHERE id = 1").fetchone()
    if row is None:
        return None
    try:
        catalogo = json.loads(row["datos"])
    except (TypeError, ValueError):
        return None
    if not es_catalogo_valido(catalogo):
        return None
    return catalogo, row["guardado_en"]
