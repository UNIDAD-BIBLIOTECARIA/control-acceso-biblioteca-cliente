"""Cuerpos JSON que el kiosko manda al servidor.

Es el único lugar donde se arman, y `tests/test_contrato_api.py` los valida
contra el `openapi.json` del servidor (ver `servidor/exportar_openapi.py` en ese
repo). Cada función copia solo los campos que el servidor define: un campo que
el servidor no conoce lo descarta Pydantic sin avisar, así que mandar de más
esconde un renombre (el dato se perdería en silencio).

Los campos opcionales vacíos (`""`) se mandan como `null`. La caché local guarda
`""` donde el servidor tenía NULL (`db/estudiantes.py`), y para el servidor `""`
no es un valor válido en todos los campos: un `sexo` vacío hacía rechazar con
422 cada heartbeat de `/estado` y el lote entero de `/sync`.

Sin efectos secundarios al importar (no lee config.ini).
"""

_CAMPOS_PERSONALES = ("nombre", "carrera", "facultad", "sexo", "fecha_nacimiento")
_CAMPOS_SESION = ("id", "pc_id", "carnet", "hora_inicio", "hora_fin", "fecha", "sincronizado", "timestamp_sync")
_CAMPOS_HARDWARE = (
    "hostname", "mac", "cpu", "ram_total_mb", "almacenamiento_total_gb", "sistema_operativo",
    "temperatura_cpu_c", "disco_smart_ok", "horas_uso_acumuladas", "ultima_lectura",
)


def _o_none(valor):
    return None if valor == "" else valor


def estudiante(datos: dict) -> dict:
    """`POST /estudiantes` y `PUT /estudiantes/{carnet}`. `datos` puede ser una fila de la
    caché (con columnas internas como `sincronizado`), que no se envían."""
    payload = {"carnet": datos["carnet"], "nombre": datos.get("nombre") or ""}
    for campo in ("fecha_nacimiento", "carrera", "facultad", "sexo", "fecha_registro"):
        payload[campo] = _o_none(datos.get(campo))
    return payload


def estado(pc_id: str, pc_nombre: str, sesion: dict) -> dict:
    """`POST /estado` (heartbeat). `sesion` es lo que devuelve `ServicioKiosko.estado_sesion()`."""
    payload = {
        "pc_id": pc_id,
        "pc_nombre": _o_none(pc_nombre),
        "sesion_activa": bool(sesion.get("activa")),
        "carnet": _o_none(sesion.get("carnet")),
        "hora_inicio": _o_none(sesion.get("hora_inicio")),
    }
    for campo in _CAMPOS_PERSONALES:
        payload[campo] = _o_none(sesion.get(campo))
    return payload


def sesion(fila: dict, est: dict | None) -> dict:
    """Una sesión de `sesiones_pendientes`, con los datos del estudiante de la caché si los
    hay (el servidor los usa para crear la ficha si todavía no la tiene)."""
    payload = {campo: fila.get(campo) for campo in _CAMPOS_SESION}
    payload["carnet"] = _o_none(payload["carnet"])
    if est:
        for campo in _CAMPOS_PERSONALES:
            payload[campo] = _o_none(est.get(campo))
    return payload


def sync(pc_id: str, pc_nombre: str, sesiones: list[dict]) -> dict:
    """`POST /sync`. `sesiones` ya armadas con `sesion()`."""
    return {"pc_id": pc_id, "pc_nombre": _o_none(pc_nombre), "sesiones": sesiones}


def hardware(lectura: dict) -> dict:
    """`POST /pcs/{pc_id}/hardware`. El `pc_id` va en la ruta, no en el cuerpo."""
    return {campo: lectura.get(campo) for campo in _CAMPOS_HARDWARE}
