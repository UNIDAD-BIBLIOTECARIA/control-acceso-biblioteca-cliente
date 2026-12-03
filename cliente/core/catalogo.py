"""Catálogo de facultades y carreras del formulario de registro.

La fuente es el servidor (`GET /estudiantes/catalogo`, ver
`servidor/models/catalogo.py` en el repo del servidor): el servicio lo descarga
en el ciclo de sync, lo guarda en la base local (`db/catalogo.py`) y se lo da a
la UI con la operación `catalogo`. `CATALOGO_RESPALDO` solo se usa si este
kiosko todavía no pudo descargarlo nunca (instalación nueva sin red), así que
no hace falta actualizarlo cuando cambia una carrera: alcanza con cambiar el
servidor.

Mismo formato que el servidor: facultad -> carreras. Una facultad que empieza
con "Extensión " es una sede sin departamentos ("Extensión La Unión" se muestra
como la sede "La Unión"); las demás son departamentos de la sede San Miguel.

Este módulo no importa nada de la app: lo usan tanto el servicio como la UI.
"""

SEDE_SAN_MIGUEL = "San Miguel"
PREFIJO_EXTENSION = "Extensión "

# Topes para no aceptar del servidor (o de una base local alterada) algo que no
# entre en un mensaje del socket de la UI (64 KiB, core/ipc.py).
MAX_FACULTADES = 50
MAX_CARRERAS_POR_FACULTAD = 60
MAX_LONGITUD_NOMBRE = 255

CATALOGO_RESPALDO: dict[str, list[str]] = {
    "Departamento de Ingeniería y Arquitectura": [
        "Arquitectura",
        "Ingeniería Civil",
        "Ingeniería Industrial",
        "Ingeniería Mecánica",
        "Ingeniería Eléctrica",
        "Ingeniería en Sistemas Informáticos",
    ],
    "Departamento de Ciencias Económicas": [
        "Licenciatura en Administración de Empresas",
        "Licenciatura en Contaduría Pública",
        "Licenciatura en Economía",
        "Licenciatura en Mercadeo Internacional",
        "Licenciatura en Logística Comercial Internacional (Modalidad a Distancia)",
    ],
    "Departamento de Ciencias y Humanidades": [
        "Licenciatura en Psicología",
        "Licenciatura en Sociología",
        "Licenciatura en Letras",
        "Licenciatura en Trabajo Social",
        "Licenciatura en Lenguas Modernas Especialidad Francés e Inglés",
        "Licenciatura en Ciencias de la Educación",
        "Licenciatura en Educación Inicial y Parvularia",
        "Profesorado en Educación Inicial y Parvularia",
        "Profesorado en Educación Básica",
        "Profesorado en Ciencias Sociales",
        "Profesorado en Idioma Inglés",
    ],
    "Departamento de Ciencias Naturales y Matemática": [
        "Licenciatura en Biología",
        "Licenciatura en Ciencias Químicas",
        "Licenciatura en Física",
        "Licenciatura en Matemática",
        "Profesorado en Biología",
        "Profesorado en Física",
        "Profesorado en Matemática",
        "Profesorado en Química",
    ],
    "Departamento de Medicina": [
        "Doctorado en Medicina",
        "Licenciatura en Laboratorio Clínico",
        "Licenciatura en Fisioterapia y Terapia Ocupacional",
        "Licenciatura en Anestesiología e Inhaloterapia",
    ],
    "Departamento de Química y Farmacia": [
        "Licenciatura en Química y Farmacia",
    ],
    "Departamento de Ciencias Agronómicas": [
        "Ingeniería Agronómica",
    ],
    "Departamento de Jurisprudencia y Ciencias Sociales": [
        "Licenciatura en Ciencias Jurídicas",
    ],
    "Extensión San Francisco Gotera (Morazán)": [
        "Técnico en Veterinaria y Zootecnia",
        "Técnico en Agricultura Sostenible",
        "Técnico en Turismo Ecológico y Cultural",
        "Técnico en Gestión del Desarrollo Territorial",
    ],
    "Extensión La Unión": [
        "Técnico en Veterinaria y Zootecnia",
    ],
}


def _nombre_valido(valor) -> bool:
    return isinstance(valor, str) and 0 < len(valor.strip()) <= MAX_LONGITUD_NOMBRE


def es_catalogo_valido(catalogo) -> bool:
    """True si `catalogo` tiene la forma facultad -> lista de carreras, sin vacíos y dentro
    de los topes. Lo que llega del servidor o de la base local se revisa antes de usarlo."""
    if not isinstance(catalogo, dict) or not 0 < len(catalogo) <= MAX_FACULTADES:
        return False
    for facultad, carreras in catalogo.items():
        if not _nombre_valido(facultad) or facultad.strip() == PREFIJO_EXTENSION.strip():
            return False
        if not isinstance(carreras, list) or not 0 < len(carreras) <= MAX_CARRERAS_POR_FACULTAD:
            return False
        if not all(_nombre_valido(c) for c in carreras):
            return False
    return True


def dividir_por_sede(catalogo: dict[str, list[str]]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Separa el catálogo como lo muestra el formulario: (departamentos de San Miguel,
    sede de extensión -> carreras)."""
    departamentos: dict[str, list[str]] = {}
    extensiones: dict[str, list[str]] = {}
    for facultad, carreras in catalogo.items():
        if facultad.startswith(PREFIJO_EXTENSION):
            extensiones[facultad[len(PREFIJO_EXTENSION):]] = list(carreras)
        else:
            departamentos[facultad] = list(carreras)
    return departamentos, extensiones
