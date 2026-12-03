"""Cliente HTTP del kiosko hacia el servidor: URL base, headers de la PC, TLS y
timeouts en un solo lugar.

Usa una `requests.Session` por hilo en vez de `requests.get/post` sueltos: cada
llamada suelta abría una conexión TCP + TLS nueva, y el hilo de sync hace varias
por ciclo (estado, estudiantes pendientes, sesiones) cada 30 s. Con la sesión,
la conexión queda abierta y se reutiliza. Es una por hilo porque `Session` no
garantiza ser segura entre hilos, y en el servicio la usan a la vez el hilo de
sync, el agente de hardware y los hilos que atienden a la UI.
"""
import threading

import requests
from core.config import KIOSK_API_KEY, PC_ID, SERVER_URL, VERIFY_TLS

from network.errores import ServidorNoDisponible, SinConexion

# Por tipo de operación: las consultas que esperan la UI, cortas; /sync puede
# llevar cientos de sesiones y tarda más en procesarse del lado del servidor.
TIMEOUT_CONSULTA = 8
TIMEOUT_HEARTBEAT = 5
TIMEOUT_SYNC = 15

_local = threading.local()


def _sesion() -> requests.Session:
    sesion = getattr(_local, "sesion", None)
    if sesion is None:
        sesion = requests.Session()
        sesion.verify = VERIFY_TLS
        if KIOSK_API_KEY:
            sesion.headers.update({"X-Kiosk-Key": KIOSK_API_KEY, "X-PC-Id": PC_ID})
        _local.sesion = sesion
    return sesion


def pedir(metodo: str, ruta: str, *, timeout: float = TIMEOUT_CONSULTA, json=None) -> requests.Response:
    """Hace el request y devuelve la respuesta, sea cual sea su código HTTP.

    Lanza `SinConexion` si no se pudo llegar al servidor (sin red, DNS, conexión
    rechazada o que no se estableció a tiempo) y `ServidorNoDisponible` si se llegó
    pero no hubo respuesta usable (no contestó a tiempo, conexión cortada a la mitad).
    Cualquier otra excepción es un bug y se propaga."""
    try:
        return _sesion().request(metodo, f"{SERVER_URL}{ruta}", json=json, timeout=timeout)
    except requests.ConnectionError as exc:  # incluye ConnectTimeout
        raise SinConexion(str(exc)) from exc
    except requests.RequestException as exc:
        raise ServidorNoDisponible(str(exc)) from exc


def json_o_none(respuesta: requests.Response):
    """Cuerpo JSON de la respuesta, o None si no es JSON válido."""
    try:
        return respuesta.json()
    except ValueError:
        return None
