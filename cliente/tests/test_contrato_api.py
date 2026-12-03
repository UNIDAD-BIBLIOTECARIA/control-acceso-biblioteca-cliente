"""Contrato con el servidor: cada request que arma el kiosko se valida contra el
`openapi.json` del servidor (ruta, método, parámetros, headers y cuerpo).

Los dos repos se despliegan por separado y el kiosko se actualiza solo desde
`main`, así que un campo renombrado de un lado solo se descubría en producción,
cuando el servidor empezaba a rechazar (422) o a ignorar lo que manda el kiosko.
Acá se llama a las funciones reales de network/ con `requests` interceptado y
con los payloads armados por network/payloads.py a partir de datos como los que
hay en un kiosko (incluidos los `""` de la caché).

Los objetos se validan en modo estricto: un campo que el servidor no define es
un error, aunque FastAPI lo ignoraría sin avisar.

De dónde sale el contrato, en orden:
1. `OPENAPI_SERVIDOR`: ruta al archivo (la CI lo descarga de `main` del servidor).
2. `../../control-acceso-biblioteca-servidor/openapi.json`, si los dos repos
   están clonados uno al lado del otro.
Si no lo encuentra, el módulo se salta, salvo con `CONTRATO_OBLIGATORIO=1` (CI).
"""
import copy
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

jsonschema = pytest.importorskip("jsonschema")


def _ruta_contrato() -> Path | None:
    if os.environ.get("OPENAPI_SERVIDOR"):
        return Path(os.environ["OPENAPI_SERVIDOR"])
    vecino = Path(__file__).resolve().parents[3] / "control-acceso-biblioteca-servidor" / "openapi.json"
    return vecino if vecino.exists() else None


_RUTA = _ruta_contrato()
if _RUTA is None or not _RUTA.exists():
    if os.environ.get("CONTRATO_OBLIGATORIO") == "1":
        raise RuntimeError(f"No se encontró el openapi.json del servidor ({_RUTA}); fijar OPENAPI_SERVIDOR")
    pytest.skip("sin openapi.json del servidor (fijar OPENAPI_SERVIDOR)", allow_module_level=True)

import requests  # noqa: E402
from core.config import PC_ID, SERVER_URL  # noqa: E402
from network import estudiantes as red_estudiantes  # noqa: E402
from network import hardware as red_hardware  # noqa: E402
from network import payloads  # noqa: E402
from network import sesiones as red_sesiones  # noqa: E402

# ── Validador ──────────────────────────────────────────────────────────────


class Contrato:
    def __init__(self, spec: dict):
        self.spec = spec
        self.componentes = spec.get("components", {}).get("schemas", {})
        # Las rutas fijas antes que las que tienen parámetros (/estudiantes/catalogo
        # antes que /estudiantes/{carnet}).
        self.rutas = sorted(spec["paths"].items(), key=lambda kv: (kv[0].count("{"), kv[0]))

    def _resolver(self, schema):
        """Copia de `schema` con los $ref resueltos y `additionalProperties: false` en cada
        objeto que define sus propiedades (modo estricto, ver docstring del módulo)."""
        if isinstance(schema, list):
            return [self._resolver(s) for s in schema]
        if not isinstance(schema, dict):
            return schema
        if "$ref" in schema:
            nombre = schema["$ref"].rsplit("/", 1)[-1]
            return self._resolver(copy.deepcopy(self.componentes[nombre]))
        resuelto = {k: self._resolver(v) for k, v in schema.items()}
        if resuelto.get("type") == "object" and "properties" in resuelto:
            resuelto.setdefault("additionalProperties", False)
        return resuelto

    def _errores_schema(self, valor, schema, donde: str) -> list[str]:
        validador = jsonschema.Draft202012Validator(self._resolver(schema))
        return [f"{donde}: {e.message} (en {list(e.absolute_path)})" for e in validador.iter_errors(valor)]

    def _operacion(self, metodo: str, ruta: str):
        for plantilla, operaciones in self.rutas:
            regex = "^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", re.escape(plantilla).replace(r"\{", "{").replace(r"\}", "}")) + "$"
            m = re.match(regex, ruta)
            if m:
                if metodo.lower() not in operaciones:
                    return plantilla, None, m.groupdict()
                return plantilla, operaciones[metodo.lower()], m.groupdict()
        return None, None, {}

    def validar(self, metodo: str, url: str, headers: dict | None, cuerpo) -> list[str]:
        partes = urlsplit(url)
        ruta = partes.path[len(urlsplit(SERVER_URL).path.rstrip("/")):] or "/"
        plantilla, op, valores_ruta = self._operacion(metodo, ruta)
        if plantilla is None:
            return [f"{metodo} {ruta}: la ruta no existe en el servidor"]
        if op is None:
            return [f"{metodo} {ruta}: el servidor no acepta {metodo} en {plantilla}"]

        donde = f"{metodo} {plantilla}"
        errores = []
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        query = dict(parse_qsl(partes.query))
        parametros = {(p["in"], p["name"].lower() if p["in"] == "header" else p["name"]): p for p in op.get("parameters", [])}
        for nombre in query:
            if ("query", nombre) not in parametros:
                errores.append(f"{donde}: parámetro de query desconocido {nombre!r}")
        for (lugar, nombre), p in parametros.items():
            valor = {"path": valores_ruta, "header": headers, "query": query}.get(lugar, {}).get(nombre)
            if valor is None:
                if p.get("required"):
                    errores.append(f"{donde}: falta el parámetro obligatorio {nombre!r} ({lugar})")
                continue
            errores += self._errores_schema(valor, p.get("schema", {}), f"{donde} [{lugar} {nombre}]")

        cuerpo_spec = op.get("requestBody")
        if cuerpo is None:
            if cuerpo_spec and cuerpo_spec.get("required"):
                errores.append(f"{donde}: el servidor exige un cuerpo JSON")
        elif not cuerpo_spec:
            errores.append(f"{donde}: el servidor no espera cuerpo")
        else:
            schema = cuerpo_spec["content"]["application/json"]["schema"]
            errores += self._errores_schema(cuerpo, schema, f"{donde} [cuerpo]")
        return errores


@pytest.fixture(scope="module")
def contrato():
    return Contrato(json.loads(_RUTA.read_text(encoding="utf-8")))


class _Respuesta:
    def __init__(self, status_code=200, cuerpo=None):
        self.status_code = status_code
        self._cuerpo = {} if cuerpo is None else cuerpo

    def json(self):
        return self._cuerpo


@pytest.fixture
def enviados(monkeypatch):
    """Intercepta `requests.Session.send`, que recibe el request ya preparado (con los
    headers de la sesión de network/http.py incluidos), y guarda (método, url,
    headers, cuerpo)."""
    lista = []

    def send(self, preparado, **_):
        cuerpo = json.loads(preparado.body) if preparado.body else None
        lista.append((preparado.method, preparado.url, dict(preparado.headers), cuerpo))
        return _Respuesta()

    monkeypatch.setattr(requests.Session, "send", send)
    return lista


def _validar_todo(contrato, enviados):
    assert enviados, "no se envió ningún request"
    for _metodo, _url, headers, _cuerpo in enviados:
        # Las rutas de kiosko declaran estos headers como opcionales (también
        # aceptan JWT de admin), así que el contrato no los exige: se comprueba acá.
        assert headers.get("X-Kiosk-Key") and headers.get("X-PC-Id") == PC_ID
    errores = [e for metodo, url, headers, cuerpo in enviados for e in contrato.validar(metodo, url, headers, cuerpo)]
    assert not errores, "\n".join(errores)


# ── Datos como los de un kiosko ────────────────────────────────────────────

ESTUDIANTE = {
    "carnet": "AB12345",
    "nombre": "Ana Pérez",
    "fecha_nacimiento": "2003",
    "carrera": "Ingeniería Civil",
    "facultad": "Departamento de Ingeniería y Arquitectura",
    "sexo": "F",
}

# Ficha que vino del servidor con datos en NULL: la caché la guarda con "" (ver
# db/estudiantes.py::guardar_estudiante_del_servidor), y tiene columnas internas.
ESTUDIANTE_DE_CACHE = {
    "carnet": "CD54321",
    "nombre": "Beto Ruiz",
    "fecha_nacimiento": "",
    "carrera": "",
    "facultad": "",
    "sexo": "",
    "sincronizado": 0,
    "pendiente_modo": "actualizar",
}

FILA_SESION = {
    "id": "6f1c2a8e-5b1f-4c38-9d55-2d8b8f3f0e11",
    "pc_id": PC_ID,
    "carnet": "AB12345",
    "hora_inicio": "2026-12-03T08:00:00.123456-06:00",
    "hora_fin": "2026-12-03T09:00:00.654321-06:00",
    "fecha": "2026-12-03",
    "sincronizado": 0,
    "timestamp_sync": None,
}


# ── Tests ──────────────────────────────────────────────────────────────────

def test_consultas_de_estudiante_y_catalogo(contrato, enviados):
    red_estudiantes.obtener_estudiante("AB12345")
    red_estudiantes.obtener_catalogo()
    _validar_todo(contrato, enviados)


@pytest.mark.parametrize("est", [
    {**ESTUDIANTE, "fecha_registro": "2026-12-03"},  # alta desde el formulario
    ESTUDIANTE_DE_CACHE,  # reenvío de un pendiente desde la caché
], ids=["formulario", "cache"])
def test_alta_y_edicion_de_estudiante(contrato, enviados, est):
    red_estudiantes.registrar_estudiante(est)
    red_estudiantes.actualizar_estudiante(est["carnet"], est)
    _validar_todo(contrato, enviados)


@pytest.mark.parametrize("sesion", [
    {"activa": False, "carnet": None, "nombre": None, "hora_inicio": None,
     "carrera": None, "facultad": None, "sexo": None, "fecha_nacimiento": None},
    {"activa": True, "hora_inicio": FILA_SESION["hora_inicio"], **ESTUDIANTE},
    {"activa": True, "hora_inicio": FILA_SESION["hora_inicio"], **ESTUDIANTE_DE_CACHE},
    {"activa": True, "hora_inicio": FILA_SESION["hora_inicio"], "carnet": None, "nombre": "Docente",
     "carrera": None, "facultad": None, "sexo": None, "fecha_nacimiento": None},
], ids=["sin-sesion", "estudiante", "estudiante-con-vacios", "invitado"])
def test_heartbeat_de_estado(contrato, enviados, sesion):
    red_sesiones.enviar_estado(payloads.estado(PC_ID, "PC-TEST", sesion))
    _validar_todo(contrato, enviados)


def test_sync_de_sesiones(contrato, enviados):
    sesiones = [
        payloads.sesion(FILA_SESION, ESTUDIANTE),
        payloads.sesion({**FILA_SESION, "id": "otra", "carnet": "CD54321"}, ESTUDIANTE_DE_CACHE),
        payloads.sesion({**FILA_SESION, "id": "invitado", "carnet": None}, None),
    ]
    red_sesiones.enviar_sesiones(payloads.sync(PC_ID, "PC-TEST", sesiones))
    _validar_todo(contrato, enviados)


def test_lectura_de_hardware(contrato, enviados):
    lectura = {
        "hostname": "kiosko-01", "mac": "b8:27:eb:01:00:01", "cpu": "Intel Core i5-8500",
        "ram_total_mb": 8192, "almacenamiento_total_gb": 256, "sistema_operativo": "Ubuntu 24.04",
        "temperatura_cpu_c": None, "disco_smart_ok": None, "horas_uso_acumuladas": 12.5,
        "ultima_lectura": "2026-12-03T08:00:00-06:00",
    }
    red_hardware.enviar_hardware(PC_ID, payloads.hardware(lectura))
    _validar_todo(contrato, enviados)


# ── El validador detecta lo que tiene que detectar ─────────────────────────

@pytest.mark.parametrize("metodo,url,cuerpo,esperado", [
    ("POST", "/estado", {"pc_id": "PC-01", "sesion_activa": True, "carrera_nombre": "x"}, "carrera_nombre"),
    ("POST", "/estado", {"pc_id": "PC-01", "sesion_activa": True, "sexo": ""}, "sexo"),
    ("POST", "/estado", {"pc_id": "PC-01"}, "sesion_activa"),
    ("POST", "/estado/v2", {}, "no existe"),
    ("DELETE", "/sync", None, "no acepta"),
    ("POST", "/pcs/PC 01/hardware", {"horas_uso_acumuladas": 1.0}, "pc_id"),
], ids=["campo-desconocido", "enum-vacio", "falta-obligatorio", "ruta", "metodo", "path-param"])
def test_el_validador_detecta_desvios(contrato, metodo, url, cuerpo, esperado):
    errores = contrato.validar(metodo, f"{SERVER_URL}{url}", {"X-PC-Id": "PC-01", "X-Kiosk-Key": "k"}, cuerpo)
    assert any(esperado in e for e in errores), errores
