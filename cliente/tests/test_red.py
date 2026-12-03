"""Tests de la capa de red (network/http.py y quienes la usan): cómo se clasifica
cada fallo (SinConexion / ServidorNoDisponible / respuesta), que la Session se
reutiliza, y que sin el ping previo a /health el resto del código decide igual
que antes. `requests.Session.send` se reemplaza: no se abre ningún socket."""
import threading

import pytest
import requests
from core.config import PC_ID
from core.estudiantes_sync import sincronizar_pendientes
from db.estudiantes import guardar_estudiante_cache, obtener_estudiantes_pendientes
from network import estudiantes, hardware, http, sesiones
from network.errores import CarnetYaRegistrado, ServidorNoDisponible, SinConexion


class _Respuesta:
    def __init__(self, status_code=200, cuerpo=None, json_valido=True):
        self.status_code = status_code
        self._cuerpo = cuerpo
        self._json_valido = json_valido

    def json(self):
        if not self._json_valido:
            raise ValueError("no es JSON")
        return self._cuerpo


@pytest.fixture
def servidor(monkeypatch):
    """`servidor.responder(...)` fija lo que devuelve (o lanza) el próximo request."""
    estado = {"resultado": _Respuesta(200, {}), "preparados": []}

    def send(self, preparado, **_):
        estado["preparados"].append(preparado)
        if isinstance(estado["resultado"], Exception):
            raise estado["resultado"]
        return estado["resultado"]

    monkeypatch.setattr(requests.Session, "send", send)

    class Control:
        preparados = estado["preparados"]

        def responder(self, resultado):
            estado["resultado"] = resultado

    return Control()


# --- network/http.py ---------------------------------------------------------

@pytest.mark.parametrize("excepcion", [requests.ConnectionError("rechazada"), requests.ConnectTimeout("sin ruta")])
def test_no_llegar_al_servidor_es_sin_conexion(servidor, excepcion):
    servidor.responder(excepcion)
    with pytest.raises(SinConexion):
        http.pedir("GET", "/x")


@pytest.mark.parametrize("excepcion", [requests.ReadTimeout("lento"), requests.exceptions.ChunkedEncodingError("cortada")])
def test_llegar_sin_respuesta_usable_no_es_sin_conexion(servidor, excepcion):
    servidor.responder(excepcion)
    with pytest.raises(ServidorNoDisponible) as exc:
        http.pedir("GET", "/x")
    assert not isinstance(exc.value, SinConexion)


def test_un_bug_no_se_disfraza_de_fallo_de_red(servidor):
    servidor.responder(TypeError("bug"))
    with pytest.raises(TypeError):
        http.pedir("GET", "/x")


def test_la_respuesta_vuelve_sea_cual_sea_el_codigo(servidor):
    servidor.responder(_Respuesta(503))
    assert http.pedir("GET", "/x").status_code == 503


def test_sesion_con_headers_de_la_pc_y_reutilizada_en_el_hilo(servidor):
    http.pedir("GET", "/a")
    http.pedir("POST", "/b", json={"k": 1})
    assert http._sesion() is http._sesion()
    primero, segundo = servidor.preparados
    assert primero.headers["X-PC-Id"] == PC_ID and primero.headers["X-Kiosk-Key"]
    assert segundo.url.endswith("/b") and segundo.body == b'{"k": 1}'


def test_cada_hilo_tiene_su_propia_sesion():
    otras = []
    hilo = threading.Thread(target=lambda: otras.append(http._sesion()))
    hilo.start()
    hilo.join()
    assert otras[0] is not http._sesion()


# --- network/estudiantes.py --------------------------------------------------

def test_obtener_estudiante(servidor):
    servidor.responder(_Respuesta(200, {"carnet": "AB12345"}))
    assert estudiantes.obtener_estudiante("AB12345") == {"carnet": "AB12345"}
    servidor.responder(_Respuesta(404))
    assert estudiantes.obtener_estudiante("AB12345") is None


@pytest.mark.parametrize("resultado", [
    _Respuesta(429), _Respuesta(500), _Respuesta(200, json_valido=False), _Respuesta(200, ["no", "dict"]),
    requests.ReadTimeout("lento"),
])
def test_obtener_estudiante_sin_respuesta_util_no_es_inexistente(servidor, resultado):
    servidor.responder(resultado)
    with pytest.raises(ServidorNoDisponible):
        estudiantes.obtener_estudiante("AB12345")


def test_registrar_estudiante(servidor):
    datos = {"carnet": "AB12345", "nombre": "Ana"}
    servidor.responder(_Respuesta(201))
    assert estudiantes.registrar_estudiante(datos) is True
    servidor.responder(_Respuesta(422))
    assert estudiantes.registrar_estudiante(datos) is False
    servidor.responder(requests.ReadTimeout("lento"))
    assert estudiantes.registrar_estudiante(datos) is False
    servidor.responder(_Respuesta(409))
    with pytest.raises(CarnetYaRegistrado):
        estudiantes.registrar_estudiante(datos)
    servidor.responder(requests.ConnectionError("sin red"))
    with pytest.raises(SinConexion):
        estudiantes.registrar_estudiante(datos)
    with pytest.raises(SinConexion):
        estudiantes.actualizar_estudiante("AB12345", datos)


def test_obtener_catalogo_nunca_lanza(servidor):
    servidor.responder(requests.ConnectionError("sin red"))
    assert estudiantes.obtener_catalogo() is None
    servidor.responder(_Respuesta(200, json_valido=False))
    assert estudiantes.obtener_catalogo() is None


# --- network/sesiones.py y hardware.py ---------------------------------------

def test_heartbeat_avisa_si_no_hay_red_y_si_no_devuelve_el_codigo(servidor):
    servidor.responder(_Respuesta(200))
    assert sesiones.enviar_estado({}) == 200
    servidor.responder(requests.ReadTimeout("lento"))
    assert sesiones.enviar_estado({}) is None
    servidor.responder(requests.ConnectionError("sin red"))
    with pytest.raises(SinConexion):
        sesiones.enviar_estado({})


@pytest.mark.parametrize("fallo", [requests.ConnectionError("sin red"), requests.ReadTimeout("lento")])
def test_sync_y_hardware_devuelven_none_ante_cualquier_fallo(servidor, fallo):
    servidor.responder(fallo)
    assert sesiones.enviar_sesiones({}) is None
    assert hardware.enviar_hardware(PC_ID, {}) is None


def test_hardware_devuelve_el_json_solo_si_es_un_objeto(servidor):
    servidor.responder(_Respuesta(200, {"ultimo_mantenimiento": None}))
    assert hardware.enviar_hardware(PC_ID, {}) == {"ultimo_mantenimiento": None}
    servidor.responder(_Respuesta(200, json_valido=False))
    assert hardware.enviar_hardware(PC_ID, {}) is None


# --- sin ping previo: quien llama decide con la excepción ---------------------

def test_sync_sin_red_corta_en_el_heartbeat(monkeypatch):
    import sync

    def sin_red(_payload):
        raise SinConexion("sin red")

    def no_deberia_llamarse(*_a, **_k):
        raise AssertionError("el ciclo siguió sin red")

    monkeypatch.setattr(sync, "enviar_estado", sin_red)
    monkeypatch.setattr(sync, "_sincronizar_estudiantes_pendientes", no_deberia_llamarse)
    monkeypatch.setattr(sync, "_refrescar_catalogo", no_deberia_llamarse)
    monkeypatch.setattr(sync, "enviar_por_lotes", no_deberia_llamarse)
    sync._ejecutar_ciclo()


def test_pendientes_se_detienen_si_se_corta_la_red(db_temporal):
    for carnet in ("AB00001", "AB00002", "AB00003"):
        est = {"carnet": carnet, "nombre": "X", "carrera": "", "facultad": "", "fecha_nacimiento": "", "sexo": ""}
        guardar_estudiante_cache(est, sincronizado=0, pendiente_modo="crear")

    class RedQueSeCae:
        intentos = 0

        def registrar_estudiante(self, datos):
            self.intentos += 1
            if self.intentos > 1:
                raise SinConexion("sin red")
            return True

    red = RedQueSeCae()
    resultado = sincronizar_pendientes(red)
    assert red.intentos == 2  # no siguió con el tercero
    assert resultado.sincronizados == 1
    assert len(obtener_estudiantes_pendientes()) == 2


def test_el_heartbeat_reporta_la_sesion_del_servicio(monkeypatch):
    """La sesión activa vive solo en ServicioKiosko: sync la lee con la función que
    le pasa iniciar(), sin un estado global aparte que pueda desincronizarse."""
    import sync

    enviados = []
    monkeypatch.setattr(sync, "_estado_sesion", lambda: {"activa": True, "carnet": "AB12345", "nombre": "Ana"})
    monkeypatch.setattr(sync, "enviar_estado", lambda payload: enviados.append(payload) or 200)
    for paso in ("_sincronizar_estudiantes_pendientes", "_refrescar_catalogo"):
        monkeypatch.setattr(sync, paso, lambda: None)
    monkeypatch.setattr(sync, "obtener_pendientes", lambda **_: [])
    sync._ejecutar_ciclo()
    assert enviados[0]["sesion_activa"] is True and enviados[0]["carnet"] == "AB12345"
