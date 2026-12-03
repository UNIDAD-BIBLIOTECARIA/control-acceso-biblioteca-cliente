from network import http, payloads
from network.errores import CarnetYaRegistrado, ServidorNoDisponible, SinConexion


def obtener_estudiante(carnet: str) -> dict | None:
    """Devuelve la ficha, o None solo si el servidor confirma que no existe
    (404). Lanza SinConexion si no hay red y ServidorNoDisponible ante
    cualquier otro resultado: tratar un fallo de red o un 429 como «no existe»
    llevaba a registrar de nuevo un carnet que ya estaba en el servidor."""
    r = http.pedir("GET", f"/estudiantes/{carnet}")
    if r.status_code == 404:
        return None
    datos = http.json_o_none(r) if r.status_code == 200 else None
    if not isinstance(datos, dict):
        raise ServidorNoDisponible(f"HTTP {r.status_code}")
    return datos


def obtener_catalogo() -> dict | None:
    """Facultades y carreras válidas según el servidor, o None si no se pudo
    obtener. Quien lo usa valida la forma del contenido."""
    try:
        r = http.pedir("GET", "/estudiantes/catalogo")
    except ServidorNoDisponible:
        return None
    return http.json_o_none(r) if r.status_code == 200 else None


def registrar_estudiante(datos: dict) -> bool:
    """True si el servidor creó la ficha, False si la rechazó o no contestó.
    Lanza SinConexion si no hay red, y CarnetYaRegistrado si el carnet ya
    existía: no es un éxito, porque la ficha del servidor no tiene por qué
    coincidir con `datos`."""
    try:
        r = http.pedir("POST", "/estudiantes", json=payloads.estudiante(datos))
    except ServidorNoDisponible as exc:
        if isinstance(exc, SinConexion):
            raise
        return False
    if r.status_code == 409:
        raise CarnetYaRegistrado(datos.get("carnet"))
    return r.status_code in (200, 201)


def actualizar_estudiante(carnet: str, datos: dict) -> bool:
    """True si el servidor aceptó la edición. Lanza SinConexion si no hay red."""
    try:
        r = http.pedir("PUT", f"/estudiantes/{carnet}", json=payloads.estudiante(datos))
    except ServidorNoDisponible as exc:
        if isinstance(exc, SinConexion):
            raise
        return False
    return r.status_code in (200, 201)
