"""Descarga del catálogo de facultades y carreras desde el servidor. Lo usa sync/.

Sin efectos secundarios al importar: la descarga llega como parámetro, igual
que en core/estudiantes_sync.py.
"""
import time
from collections.abc import Callable

from db.catalogo import guardar_catalogo, obtener_catalogo

from core.catalogo import es_catalogo_valido

# El catálogo cambia muy de vez en cuando (una carrera nueva por año, a lo
# sumo): no vale la pena pedirlo en cada ciclo de sync.
INTERVALO_SEGUNDOS = 60 * 60


def refrescar_catalogo(
    descargar: Callable[[], dict | None],
    *,
    intervalo: float = INTERVALO_SEGUNDOS,
    reloj: Callable[[], float] = time.time,
) -> bool | None:
    """Descarga el catálogo si el guardado tiene más de `intervalo` segundos (o no hay
    ninguno) y lo guarda. Devuelve True si cambió, False si se descargó y era igual, y None
    si no tocaba descargarlo o la descarga falló (se reintenta en el próximo ciclo)."""
    guardado = obtener_catalogo()
    ahora = reloj()
    if guardado is not None and ahora - guardado[1] < intervalo:
        return None
    nuevo = descargar()
    if not es_catalogo_valido(nuevo):
        return None
    guardar_catalogo(nuevo, guardado_en=ahora)
    return guardado is None or guardado[0] != nuevo
