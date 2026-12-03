"""Errores de las llamadas al servidor que quien llama tiene que distinguir
de un simple «no se pudo». Van aparte de network/ para poder importarlos sin
cargar core.config (servicio/ y los tests los usan)."""


class ServidorNoDisponible(Exception):
    """No hubo una respuesta que permita saber el resultado: el servidor no
    contestó a tiempo, cortó la conexión, 429 (límite de consultas) o 5xx."""


class SinConexion(ServidorNoDisponible):
    """Ni siquiera se pudo llegar al servidor: sin red, DNS, conexión rechazada
    o que no se estableció a tiempo. Es el caso en que el kiosko trabaja sin
    conexión (registro offline, sesiones a la cola). Subclase de
    ServidorNoDisponible: quien no necesita distinguirlos atrapa solo esa."""


class CarnetYaRegistrado(Exception):
    """El servidor ya tiene una ficha con ese carnet (409)."""
