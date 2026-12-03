from network import http
from network.errores import ServidorNoDisponible, SinConexion


def enviar_estado(payload: dict) -> int | None:
    """Heartbeat (`POST /estado`). Devuelve el código HTTP, o None si el servidor
    no contestó. Lanza SinConexion si no hay red: es la primera llamada de cada
    ciclo de sync y la que decide si vale la pena seguir con el resto."""
    try:
        return http.pedir("POST", "/estado", json=payload, timeout=http.TIMEOUT_HEARTBEAT).status_code
    except SinConexion:
        raise
    except ServidorNoDisponible:
        return None


def enviar_sesiones(payload: dict) -> int | None:
    """Devuelve el código HTTP de la respuesta, o None si no hubo respuesta.
    Quien llama necesita distinguir un 422 (el lote tiene datos inválidos y
    reenviarlo igual no sirve) de un fallo de red o un 429 (reintentar)."""
    try:
        return http.pedir("POST", "/sync", json=payload, timeout=http.TIMEOUT_SYNC).status_code
    except ServidorNoDisponible:
        return None
