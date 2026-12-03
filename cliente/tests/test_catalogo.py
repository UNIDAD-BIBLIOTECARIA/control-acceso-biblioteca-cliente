"""Tests del catálogo de facultades y carreras: el servidor es la fuente, el servicio lo
guarda en la base local (db/catalogo.py) y lo refresca cada hora (core/catalogo_sync.py), y
la copia embebida (core/catalogo.py) solo se usa si nunca se pudo descargar."""
import sqlite3

import pytest
from core.catalogo import CATALOGO_RESPALDO, dividir_por_sede, es_catalogo_valido
from core.catalogo_sync import refrescar_catalogo
from db import connection as db_connection
from db.catalogo import guardar_catalogo, obtener_catalogo
from servicio.operaciones import ServicioKiosko
from servicio.servidor import despachar

CATALOGO_SERVIDOR = {
    "Departamento de Ingeniería y Arquitectura": ["Ingeniería Civil", "Ingeniería en Ciencia de Datos"],
    "Extensión La Unión": ["Técnico en Veterinaria y Zootecnia"],
}


# --- formato -----------------------------------------------------------------

def test_la_copia_embebida_es_un_catalogo_valido():
    assert es_catalogo_valido(CATALOGO_RESPALDO)


@pytest.mark.parametrize("catalogo", [
    None,
    [],
    {},
    {"Facultad": []},
    {"Facultad": "Carrera"},
    {"Facultad": ["", "Carrera"]},
    {"": ["Carrera"]},
    {"Extensión ": ["Carrera"]},
    {"Facultad": [123]},
    {"Facultad": ["x" * 256]},
    {f"Facultad {i}": ["Carrera"] for i in range(51)},
])
def test_rechaza_catalogos_mal_formados(catalogo):
    assert not es_catalogo_valido(catalogo)


def test_dividir_por_sede_separa_departamentos_de_extensiones():
    departamentos, extensiones = dividir_por_sede(CATALOGO_RESPALDO)
    assert "Departamento de Medicina" in departamentos
    assert set(extensiones) == {"San Francisco Gotera (Morazán)", "La Unión"}
    assert not any(d.startswith("Extensión") for d in departamentos)


# --- caché en SQLite ---------------------------------------------------------

def test_cache_guarda_y_devuelve_el_catalogo(db_temporal):
    assert obtener_catalogo() is None
    guardar_catalogo(CATALOGO_SERVIDOR, guardado_en=1000.0)
    assert obtener_catalogo() == (CATALOGO_SERVIDOR, 1000.0)


def test_cache_no_guarda_un_catalogo_invalido(db_temporal):
    with pytest.raises(ValueError):
        guardar_catalogo({"Facultad": []})
    assert obtener_catalogo() is None


def test_cache_ignora_lo_guardado_si_esta_corrupto(db_temporal):
    conn = sqlite3.connect(db_connection.DB_PATH)
    conn.execute("INSERT INTO catalogo_cache (id, datos, guardado_en) VALUES (1, 'no es json', 0)")
    conn.commit()
    conn.close()
    assert obtener_catalogo() is None


# --- refresco desde el servidor ---------------------------------------------

class _Descarga:
    def __init__(self, respuesta):
        self.respuesta = respuesta
        self.llamadas = 0

    def __call__(self):
        self.llamadas += 1
        return self.respuesta


def test_sin_cache_descarga_y_guarda(db_temporal):
    descarga = _Descarga(CATALOGO_SERVIDOR)
    assert refrescar_catalogo(descarga, reloj=lambda: 1000.0) is True
    assert obtener_catalogo() == (CATALOGO_SERVIDOR, 1000.0)


def test_no_vuelve_a_descargar_antes_del_intervalo(db_temporal):
    guardar_catalogo(CATALOGO_SERVIDOR, guardado_en=1000.0)
    descarga = _Descarga(CATALOGO_SERVIDOR)
    assert refrescar_catalogo(descarga, intervalo=3600, reloj=lambda: 1000.0 + 3599) is None
    assert descarga.llamadas == 0


def test_despues_del_intervalo_descarga_e_informa_si_cambio(db_temporal):
    guardar_catalogo(CATALOGO_SERVIDOR, guardado_en=1000.0)
    assert refrescar_catalogo(_Descarga(CATALOGO_SERVIDOR), intervalo=3600, reloj=lambda: 5000.0) is False
    assert obtener_catalogo()[1] == 5000.0  # igual, pero cuenta como recién revisado

    nuevo = {**CATALOGO_SERVIDOR, "Departamento de Medicina": ["Doctorado en Medicina"]}
    assert refrescar_catalogo(_Descarga(nuevo), intervalo=3600, reloj=lambda: 9000.0) is True
    assert obtener_catalogo()[0] == nuevo


@pytest.mark.parametrize("respuesta", [None, {"Facultad": []}, ["no", "es", "un", "dict"]])
def test_si_la_descarga_falla_conserva_el_catalogo_anterior(db_temporal, respuesta):
    guardar_catalogo(CATALOGO_SERVIDOR, guardado_en=0.0)
    assert refrescar_catalogo(_Descarga(respuesta), reloj=lambda: 1e9) is None
    # Sin tocar `guardado_en`: se reintenta en el próximo ciclo, no dentro de una hora.
    assert obtener_catalogo() == (CATALOGO_SERVIDOR, 0.0)


# --- operación "catalogo" del servicio --------------------------------------

def _servicio():
    return ServicioKiosko(
        pc_id="PC-TEST", duracion_sesion_ms=3_600_000, admin_pin_hash="",
        bloquear_atajos=True, red=None, forzar_sync=lambda: None,
    )


def test_servicio_usa_la_copia_embebida_si_nunca_descargo(db_temporal):
    assert _servicio().catalogo() == CATALOGO_RESPALDO


def test_servicio_entrega_el_catalogo_del_servidor(db_temporal):
    guardar_catalogo(CATALOGO_SERVIDOR)
    respuesta = despachar(_servicio(), {"op": "catalogo", "args": {}})
    assert respuesta == {"ok": True, "resultado": CATALOGO_SERVIDOR}


def test_operacion_catalogo_no_acepta_argumentos(db_temporal):
    respuesta = despachar(_servicio(), {"op": "catalogo", "args": {"facultad": "x"}})
    assert respuesta["ok"] is False
