"""Lo que corre en GitHub Actions: ciclo completo, historial en estado/, acciones manuales y la web.

Todo en modo demo y en una carpeta temporal: no necesita internet ni toca el historial real.
"""
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from backend import config, ejecutar, persistencia, reloj
from backend.db import filas, tx

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVOS_WEB = ["estado.json", "panel.json", "competiciones.json", "predicciones_7.json", "predicciones_30.json",
                "tickets.json", "rendimiento.json", "archivo.json", "config.json", "pronosticos.csv", "tickets.csv"]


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


def _tabla(carpeta: Path, nombre: str) -> list[dict]:
    texto = (carpeta / f"{nombre}.jsonl").read_text(encoding="utf-8")
    return [json.loads(x) for x in texto.splitlines() if x]


def test_ciclo_completo_publica_la_web_y_guarda_el_historial(entorno):
    assert ejecutar.main([]) == 0
    estado = entorno / "estado"
    for tabla in persistencia.TABLAS:
        assert (estado / f"{tabla}.jsonl").exists(), tabla
    assert not (estado / "cuotas.jsonl").exists()
    web = entorno / "web" / "data"
    for nombre in ARCHIVOS_WEB:
        assert (web / nombre).exists(), nombre
    assert list((web / "partidos").glob("*.json")), "faltan las fichas de los partidos"

    assert _tabla(estado, "estadisticas"), "el demo debería traer estadísticas de los partidos jugados"
    pron = _tabla(estado, "pronosticos")
    assert pron and {p["mercado"] for p in pron} & {"CORNERS", "FALTAS", "TARJETAS", "TIROS"}
    assert all("cuota" not in p for p in pron)

    ts = _tabla(estado, "tickets")
    items = _tabla(estado, "ticket_items")
    assert ts, "el demo debería armar algún ticket"
    estrategias = {e["id"] for e in config.tickets()["estrategias"]}
    assert {t["estrategia"] for t in ts} <= estrategias
    for t in ts:
        suyos = [i for i in items if i["ticket_id"] == t["id"]]
        assert 1 <= len(suyos) <= config.tickets()["max_legs"]
        assert len({i["partido_id"] for i in suyos}) == len(suyos), "jugadas de partidos distintos"
        prob = 1.0
        for i in suyos:
            prob *= i["prob"]
        assert abs(prob - t["prob"]) < 1e-3
    publicados = json.loads((web / "tickets.json").read_text(encoding="utf-8"))
    assert sorted(t["id"] for t in publicados) == sorted(t["id"] for t in ts)


def test_repetir_no_duplica_tickets(entorno):
    assert ejecutar.main([]) == 0
    primero = _tabla(entorno / "estado", "tickets")
    assert ejecutar.main([]) == 0
    assert _tabla(entorno / "estado", "tickets") == primero


def test_cargar_y_guardar_no_cambia_el_historial(entorno):
    assert ejecutar.main([]) == 0
    antes = _contenido(entorno / "estado")
    persistencia.cargar()
    persistencia.guardar()
    assert _contenido(entorno / "estado") == antes


def test_marcas_de_hora_volatiles_no_se_guardan(entorno):
    assert ejecutar.main([]) == 0
    partidos = _tabla(entorno / "estado", "partidos")
    assert partidos and all(p["actualizado"] is None for p in partidos)
    assert all(p["actualizado_en"] is None for p in _tabla(entorno / "estado", "pronosticos"))


def test_pronosticos_y_tickets_se_resuelven(entorno):
    """Cuando el partido termina y llegan sus estadísticas, pronósticos y tickets reciben su resultado."""
    from backend.servicios import resultados

    assert ejecutar.main([]) == 0
    persistencia.cargar()
    with tx() as c:
        t = filas(c, "SELECT * FROM tickets ORDER BY id LIMIT 1")[0]
        items = filas(c, "SELECT * FROM ticket_items WHERE ticket_id=?", (t["id"],))
        hace_tres_horas = reloj.iso(reloj.ahora() - timedelta(hours=3))
        for it in items:
            c.execute("UPDATE partidos SET estado='FT', goles_local=2, goles_visitante=1, fecha_utc=? WHERE id=?",
                      (hace_tres_horas, it["partido_id"]))
            c.execute("""INSERT OR REPLACE INTO estadisticas(partido_id, corners_l, corners_v, faltas_l, faltas_v, amarillas_l,
                           amarillas_v, tiros_l, tiros_v, tiros_puerta_l, tiros_puerta_v) VALUES(?,6,5,12,11,2,2,14,11,5,4)""",
                      (it["partido_id"],))
    resultados.resolver()
    with tx() as c:
        items = filas(c, "SELECT * FROM ticket_items WHERE ticket_id=?", (t["id"],))
        t = filas(c, "SELECT * FROM tickets WHERE id=?", (t["id"],))[0]
        sin_resolver = filas(c, """SELECT x.* FROM pronosticos x WHERE x.resultado IS NULL
                                   AND x.partido_id IN (SELECT partido_id FROM ticket_items WHERE ticket_id=?)""", (t["id"],))
    assert all(it["resultado"] in ("gana", "pierde") for it in items)
    esperado = "acertado" if all(it["resultado"] == "gana" for it in items) else "fallado"
    assert t["estado"] == esperado and t["resuelto_en"]
    assert not sin_resolver


def test_estadisticas_que_no_llegan_dejan_el_pronostico_nulo(entorno):
    from backend.servicios import resultados

    assert ejecutar.main([]) == 0
    persistencia.cargar()
    with tx() as c:
        p = filas(c, "SELECT * FROM pronosticos WHERE mercado='FALTAS' AND resultado IS NULL LIMIT 1")[0]
        c.execute("DELETE FROM estadisticas WHERE partido_id=?", (p["partido_id"],))
        c.execute("UPDATE partidos SET estado='FT', goles_local=1, goles_visitante=0, fecha_utc=? WHERE id=?",
                  (reloj.iso(reloj.ahora() - timedelta(days=2)), p["partido_id"]))
    resultados.resolver()
    with tx() as c:
        assert filas(c, "SELECT resultado FROM pronosticos WHERE id=?", (p["id"],))[0]["resultado"] is None
        c.execute("UPDATE partidos SET fecha_utc=? WHERE id=?",
                  (reloj.iso(reloj.ahora() - timedelta(days=resultados.DIAS_SIN_ESTADISTICAS + 1)), p["partido_id"]))
    resultados.resolver()
    with tx() as c:
        assert filas(c, "SELECT resultado FROM pronosticos WHERE id=?", (p["id"],))[0]["resultado"] == "nula"


def test_anular_ticket(entorno):
    assert ejecutar.main([]) == 0
    tid = _tabla(entorno / "estado", "tickets")[0]["id"]
    assert ejecutar.main(["anular", "--id", str(tid), "--motivo", "prueba de anulación"]) == 0
    anulado = next(t for t in _tabla(entorno / "estado", "tickets") if t["id"] == tid)
    assert anulado["estado"] == "anulado" and anulado["anulado_motivo"] == "prueba de anulación"


def test_accion_con_error_no_toca_el_historial(entorno):
    assert ejecutar.main([]) == 0
    antes = _contenido(entorno / "estado")
    assert ejecutar.main(["anular", "--id", "999999", "--motivo", "no existe"]) == 1
    assert ejecutar.main(["anular", "--id", "", "--motivo", "x"]) == 1
    assert ejecutar.main(["marcador", "--id", "1", "--valor", "dos a uno"]) == 1
    assert _contenido(entorno / "estado") == antes


def test_el_archivo_de_la_temporada_1_se_conserva(entorno):
    """Los boletos con cuotas de la v1 siguen en estado/ y se publican en archivo.json."""
    assert ejecutar.main([]) == 0
    persistencia.cargar()
    with tx() as c:
        c.execute("INSERT INTO temporadas(id, nombre, inicio, bankroll_inicial, activa) VALUES(1, 'Temporada 1', '2026-11-01T00:00:00Z', 1000, 1)")
        pid = filas(c, "SELECT id FROM partidos LIMIT 1")[0]["id"]
        c.execute("""INSERT INTO boletos(id, temporada_id, tipo, stake, cuota_total, estado, ganancia, creado_en)
                     VALUES(1, 1, 'simple', 20, 1.9, 'ganado', 18, '2026-11-20T10:00:00Z')""")
        c.execute("""INSERT INTO boleto_items(boleto_id, partido_id, mercado, seleccion, linea, cuota_tomada, prob_modelo, resultado)
                     VALUES(1, ?, '1X2', 'local', 0, 1.9, 0.6, 'gana')""", (pid,))
    persistencia.guardar()
    assert ejecutar.main(["exportar"]) == 0
    assert _tabla(entorno / "estado", "boletos")[0]["ganancia"] == 18
    archivo = json.loads((entorno / "web" / "data" / "archivo.json").read_text(encoding="utf-8"))
    assert archivo["resumen"]["boletos"] == 1 and archivo["resumen"]["ganados"] == 1
    assert archivo["boletos"][0]["items"][0]["descripcion"]


def test_la_web_solo_pide_archivos_que_se_publican():
    js = (RAIZ / "web" / "app.js").read_text(encoding="utf-8")
    assert "/api/" not in js, "la web estática no puede llamar al servidor antiguo"
    pedidos = set(re.findall(r'datos\(["`]([a-z_]+)(?:\$\{[^}]+\})?\.json', js))
    publicados = {n.removesuffix(".json") for n in ARCHIVOS_WEB}
    faltan = {p for p in pedidos if p not in publicados and not any(x.startswith(p) for x in publicados)}
    assert not faltan, f"la web pide archivos que no se exportan: {faltan}"
    for descarga in re.findall(r'href="data/([a-z_]+\.csv)"', js):
        assert descarga in ARCHIVOS_WEB, descarga
    html = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")
    assert "/static/" not in html, "en GitHub Pages las rutas deben ser relativas"
    for vista in re.findall(r'href="#([a-z]+)"', html):
        assert re.search(rf"\b{vista}: vista", js), f"el menú enlaza a #{vista}, que no tiene pantalla"
