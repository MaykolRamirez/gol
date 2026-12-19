"""Lo que corre en GitHub Actions: ciclo completo, historial en estado/, acciones manuales y la web.

Todo en modo demo y en una carpeta temporal: no necesita internet ni toca el historial real.
"""
import json
import re
from pathlib import Path

import pytest

from backend import config, ejecutar, persistencia
from backend.db import filas, tx

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVOS_WEB = ["estado.json", "panel.json", "competiciones.json", "predicciones_7.json", "predicciones_30.json",
                "predicciones_90.json", "boletos.json", "rendimiento.json", "config.json", "historial.csv"]


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MODO", "demo")
    monkeypatch.setattr(config, "DIR_DATOS", tmp_path / "datos")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "datos" / "trabajo.db")
    monkeypatch.setattr(config, "ARCHIVO_CACHE", tmp_path / "datos" / "cache.jsonl")
    monkeypatch.setattr(config, "DIR_ESTADO", tmp_path / "estado")
    monkeypatch.setattr(config, "DIR_WEB_DATOS", tmp_path / "web" / "data")
    return tmp_path


def _contenido(carpeta: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(carpeta.glob("*.jsonl"))}


def _boletos(carpeta: Path) -> list[dict]:
    texto = (carpeta / "boletos.jsonl").read_text(encoding="utf-8")
    return [json.loads(x) for x in texto.splitlines() if x]


def test_ciclo_completo_publica_la_web_y_guarda_el_historial(entorno):
    assert ejecutar.main([]) == 0
    estado = entorno / "estado"
    for tabla in persistencia.TABLAS:
        assert (estado / f"{tabla}.jsonl").exists(), tabla
    web = entorno / "web" / "data"
    for nombre in ARCHIVOS_WEB:
        assert (web / nombre).exists(), nombre
    assert list((web / "partidos").glob("*.json")), "faltan las fichas de los partidos"

    # boletos automáticos, con las reglas de dinero de siempre
    bs = _boletos(estado)
    assert 1 <= len(bs) <= config.bankroll()["max_boletos_dia"]
    assert all(b["stake"] > 0 for b in bs)
    publicados = json.loads((web / "boletos.json").read_text(encoding="utf-8"))
    assert sorted(b["id"] for b in publicados) == sorted(b["id"] for b in bs)


def test_repetir_no_duplica_boletos(entorno):
    assert ejecutar.main([]) == 0
    primero = _boletos(entorno / "estado")
    assert ejecutar.main([]) == 0
    assert _boletos(entorno / "estado") == primero


def test_cargar_y_guardar_no_cambia_el_historial(entorno):
    assert ejecutar.main([]) == 0
    antes = _contenido(entorno / "estado")
    persistencia.cargar()
    persistencia.guardar()
    assert _contenido(entorno / "estado") == antes


def test_marcas_de_hora_volatiles_no_se_guardan(entorno):
    assert ejecutar.main([]) == 0
    partidos = (entorno / "estado" / "partidos.jsonl").read_text(encoding="utf-8").splitlines()
    assert partidos and all(json.loads(x)["actualizado"] is None for x in partidos)


def test_anular_y_nueva_temporada(entorno):
    assert ejecutar.main([]) == 0
    bid = _boletos(entorno / "estado")[0]["id"]
    assert ejecutar.main(["anular", "--id", str(bid), "--motivo", "prueba de anulación"]) == 0
    anulado = next(b for b in _boletos(entorno / "estado") if b["id"] == bid)
    assert anulado["estado"] == "anulado" and anulado["anulado_motivo"] == "prueba de anulación"

    assert ejecutar.main(["temporada", "--valor", "Temporada 2"]) == 0
    persistencia.cargar()
    with tx() as c:
        activas = filas(c, "SELECT nombre FROM temporadas WHERE activa=1")
    assert [t["nombre"] for t in activas] == ["Temporada 2"]


def test_accion_con_error_no_toca_el_historial(entorno):
    assert ejecutar.main([]) == 0
    antes = _contenido(entorno / "estado")
    assert ejecutar.main(["cuota", "--id", "999999999", "--valor", "1.90"]) == 1
    assert ejecutar.main(["anular", "--id", "", "--motivo", "x"]) == 1
    assert ejecutar.main(["marcador", "--id", "1", "--valor", "dos a uno"]) == 1
    assert _contenido(entorno / "estado") == antes


def test_la_web_solo_pide_archivos_que_se_publican():
    js = (RAIZ / "web" / "app.js").read_text(encoding="utf-8")
    assert "/api/" not in js, "la web estática no puede llamar al servidor antiguo"
    pedidos = set(re.findall(r'datos\(["`]([a-z_]+)(?:\$\{[^}]+\})?\.json', js))
    publicados = {n.removesuffix(".json") for n in ARCHIVOS_WEB}
    # predicciones_${diasPred} → predicciones_ ; partidos/${id} no entra en el patrón
    faltan = {p for p in pedidos if p not in publicados and not any(x.startswith(p) for x in publicados)}
    assert not faltan, f"la web pide archivos que no se exportan: {faltan}"
    html = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")
    assert "/static/" not in html, "en GitHub Pages las rutas deben ser relativas"
