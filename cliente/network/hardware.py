from network import http
from network.errores import ServidorNoDisponible


def enviar_hardware(pc_id: str, payload: dict) -> dict | None:
    """Envía la lectura de hardware al servidor. Devuelve el JSON de respuesta
    (con ultimo_mantenimiento/estado_mantenimiento) o None si falló, por la
    razón que sea: el agente reintenta en su próximo ciclo."""
    try:
        r = http.pedir("POST", f"/pcs/{pc_id}/hardware", json=payload)
    except ServidorNoDisponible:
        return None
    datos = http.json_o_none(r) if r.status_code == 200 else None
    return datos if isinstance(datos, dict) else None
