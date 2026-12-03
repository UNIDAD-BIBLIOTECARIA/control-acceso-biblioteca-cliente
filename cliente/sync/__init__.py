import logging
import os
import threading
from collections.abc import Callable
from logging.handlers import RotatingFileHandler

from core.catalogo_sync import refrescar_catalogo
from core.config import PC_ID, PC_NOMBRE, SERVER_URL, SYNC_INTERVAL
from core.estudiantes_sync import sincronizar_pendientes
from core.lotes_sync import enviar_por_lotes
from core.rutas import DATA_DIR
from db.cifrado import seudonimo
from db.estudiantes import buscar_estudiante_cache
from db.sesiones import marcar_rechazada, marcar_sincronizado, obtener_pendientes
from network import estudiantes as red_estudiantes
from network import payloads
from network.errores import SinConexion
from network.sesiones import enviar_estado, enviar_sesiones

LOG_FILE = DATA_DIR / "sync.log"

# Lo fija iniciar(): la sesión activa la conoce solo el servicio
# (ServicioKiosko.estado_sesion). Antes de eso, o en los tests, no hay sesión.
def _sin_sesion() -> dict:
    return {"activa": False}


_estado_sesion: Callable[[], dict] = _sin_sesion
log = logging.getLogger("sync")
log.setLevel(logging.INFO)
log.propagate = False
if not log.handlers:
    _formatter = logging.Formatter("%(asctime)s [SYNC] %(message)s")
    # Con rotación, como servicio.log: el servicio corre meses sin reiniciarse y un
    # FileHandler simple crecería sin límite hasta llenar el disco del kiosko.
    _archivo = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    for _handler in (_archivo, logging.StreamHandler()):
        _handler.setFormatter(_formatter)
        log.addHandler(_handler)
    if LOG_FILE.exists():
        os.chmod(LOG_FILE, 0o600)

_wake = threading.Event()


def _sincronizar_estudiantes_pendientes():
    """Reenvía al servidor los registros/actualizaciones de estudiantes que
    se guardaron localmente sin conexión (ver ui/registro.py)."""
    resultado = sincronizar_pendientes(red_estudiantes)
    if not resultado.pendientes:
        return
    for carnet in resultado.reemplazados:
        log.warning(f"El carnet {seudonimo(carnet)} ya estaba registrado en el servidor; se descartan los datos locales")
    log.info(
        f"Estudiantes pendientes: {resultado.sincronizados}/{resultado.pendientes} sincronizados, "
        f"{len(resultado.reemplazados)} reemplazados por la ficha del servidor"
    )


def _refrescar_catalogo():
    """Descarga el catálogo de carreras (como mucho una vez por hora, ver
    core/catalogo_sync.py) para que el formulario de registro use el del servidor."""
    if refrescar_catalogo(red_estudiantes.obtener_catalogo):
        log.info("Catálogo de carreras actualizado desde el servidor")


def _ejecutar_ciclo():
    # Sin ping previo a /health: el heartbeat es la primera llamada del ciclo y,
    # si no se llega al servidor, corta el resto. Va antes que los estudiantes
    # pendientes porque el servidor solo acepta que un kiosko edite la ficha del
    # estudiante con sesión activa en esa PC, y lo sabe por este heartbeat.
    try:
        enviar_estado(payloads.estado(PC_ID, PC_NOMBRE, _estado_sesion()))
    except SinConexion:
        log.info("Sin conexión — skip")
        return

    _sincronizar_estudiantes_pendientes()
    _refrescar_catalogo()

    resultado = enviar_por_lotes(
        obtener_lote=lambda n: [_enriquecer(s) for s in obtener_pendientes(limite=n)],
        enviar=lambda sesiones: enviar_sesiones(payloads.sync(PC_ID, PC_NOMBRE, sesiones)),
        marcar_enviadas=marcar_sincronizado,
        marcar_rechazadas=_marcar_rechazadas,
    )
    if resultado.enviadas or resultado.rechazadas:
        log.info(f"Sincronizadas {resultado.enviadas} sesiones, rechazadas {resultado.rechazadas}")
    elif resultado.completo:
        log.info("Sin pendientes")
    if not resultado.completo:
        log.warning("Envío de sesiones interrumpido (sin red o límite del servidor) — reintentará")


def _enriquecer(s: dict) -> dict:
    return payloads.sesion(s, buscar_estudiante_cache(s["carnet"]) if s["carnet"] else None)


def _marcar_rechazadas(ids: list):
    marcar_rechazada(ids)
    log.warning(f"El servidor rechazó por datos inválidos las sesiones {ids}; quedan guardadas localmente")


def _ciclo_sync():
    while True:
        _wake.wait(timeout=SYNC_INTERVAL)
        _wake.clear()
        try:
            _ejecutar_ciclo()
        except Exception as e:
            log.error(f"Error inesperado: {e}")


def forzar_sync():
    """Despierta el daemon para sincronizar ahora sin esperar el intervalo."""
    _wake.set()


def iniciar(estado_sesion: Callable[[], dict]):
    """`estado_sesion` devuelve la sesión activa a reportar en cada heartbeat."""
    global _estado_sesion
    _estado_sesion = estado_sesion
    t = threading.Thread(target=_ciclo_sync, daemon=True, name="sync-worker")
    t.start()
    log.info(f"Sync daemon iniciado — intervalo {SYNC_INTERVAL}s → {SERVER_URL}")
    return t
