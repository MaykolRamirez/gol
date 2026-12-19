"""Prueba con temporadas pasadas (backtest) con los CSV gratuitos de football-data.co.uk.

Cada partido se analiza solo con los partidos de su temporada jugados ANTES de su fecha, con los
mismos modelos (goles y conteo), las mismas frecuencias de liga y los mismos filtros que la web.
Así se ve qué habría pronosticado la web y si habría acertado más que "lo habitual en la liga".

Limitaciones: no hay alineaciones (se analiza como si siempre estuvieran pendientes) y cada
temporada empieza de cero (la web también usa solo la temporada actual).
"""
import copy
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .fuentes.football_data_uk import _decodificar
from .fuentes.football_data_uk import leer_csv as leer_texto_csv
from .motor import mercados
from .motor.bases import frecuencias
from .motor.conteo import ModeloConteo
from .motor.filtros import evaluar_partido
from .motor.fuerzas import Modelo
from .servicios.metricas import calibracion, cumple_variante, resumen
from .servicios.tickets import armar

# Código de football-data.co.uk -> id de la competición en config/competiciones.json
DIVISIONES = {"E0": 39, "SP1": 140, "I1": 135, "D1": 78, "F1": 61, "N1": 88, "P1": 94}
NOMBRE_DIVISION = {"E0": "Premier League", "SP1": "LaLiga", "I1": "Serie A", "D1": "Bundesliga",
                   "F1": "Ligue 1", "N1": "Eredivisie", "P1": "Primeira Liga"}
DIR_HISTORICOS = config.DIR_DATOS / "historicos"


def leer_csv(ruta: Path) -> list[dict]:
    filas = leer_texto_csv(_decodificar(Path(ruta).read_bytes()))
    filas.sort(key=lambda f: f["fecha"])
    return filas


def configuracion(cambios: dict | None = None, base: dict | None = None) -> dict:
    """Filtros de la web con ajustes. cambios = {"capa2.lift_min": 0.08, ...}."""
    cfg = copy.deepcopy(base or config.filtros())
    for ruta, valor in (cambios or {}).items():
        seccion, clave = ruta.split(".")
        cfg[seccion][clave] = valor
    return cfg


def _prob_mercado(clave: tuple, fila: dict) -> float | None:
    """Probabilidad que daba el mercado al cierre (sin margen), solo como comparación."""
    mercado, seleccion, linea = clave
    if mercado == "1X2":
        cuotas = [fila.get("cierre_local"), fila.get("cierre_empate"), fila.get("cierre_visitante")]
        if not all(cuotas):
            return None
        inv = [1 / q for q in cuotas]
        return inv[("local", "empate", "visitante").index(seleccion)] / sum(inv)
    if mercado == "GOLES" and linea == 2.5:
        mas, menos = fila.get("cierre_mas25"), fila.get("cierre_menos25")
        if not (mas and menos):
            return None
        p_mas = (1 / mas) / (1 / mas + 1 / menos)
        return p_mas if seleccion == "mas" else 1 - p_mas
    return None


def _iso(fecha: str) -> str:
    return f"{fecha}T15:00:00Z"


def simular_temporada(partidos: list[dict], division: str, temporada: str, cfg: dict) -> list[dict]:
    comp_cfg = next((c for c in config.competiciones() if c["id"] == DIVISIONES.get(division)), {})
    comp = {"tipo": comp_cfg.get("tipo", "abierta"), "confianza": comp_cfg.get("confianza_inicial", "amarilla"),
            "grupo": "ligas"}
    vida, suav, suav_e = cfg["modelo"]["vida_media_dias"], cfg["modelo"]["suavizado"], cfg["modelo"].get("suavizado_estadisticas", 4)
    ids: dict[str, int] = {}
    jugados: list[dict] = []
    salida = []
    dia_modelo, modelo, modelos, bases = None, None, {}, {}
    for n, p in enumerate(partidos):
        if dia_modelo != p["fecha"]:
            # Los modelos solo conocen los partidos de días anteriores: nada del futuro.
            ref = datetime.fromisoformat(p["fecha"]).replace(hour=12, tzinfo=timezone.utc)
            modelo = Modelo(jugados, ref, vida, suav)
            modelos = {}
            totales = {}
            for mercado, (_, col_l, col_v) in mercados.ESTADISTICAS.items():
                datos = [{"local_id": j["local_id"], "visitante_id": j["visitante_id"], "fecha_utc": j["fecha_utc"],
                          "x": j[col_l], "y": j[col_v]} for j in jugados if j[col_l] is not None and j[col_v] is not None]
                totales[mercado] = [d["x"] + d["y"] for d in datos]
                if datos:
                    modelos[mercado] = ModeloConteo(datos, ref, vida, suav_e)
            bases = frecuencias([(j["goles_local"], j["goles_visitante"]) for j in jugados], totales, cfg["lineas"],
                                cfg["frecuencia_liga_min_partidos"], (modelo.media_local, modelo.media_visitante), modelos)
            dia_modelo = p["fecha"]
        id_l = ids.setdefault(p["local"], len(ids) + 1)
        id_v = ids.setdefault(p["visitante"], len(ids) + 1)
        partido = {"local_id": id_l, "visitante_id": id_v, "local": p["local"], "visitante": p["visitante"]}
        _, pronosticos, _ = evaluar_partido(partido, comp, modelo, modelos, bases, False, cfg)
        for x in pronosticos:
            clave = (x["mercado"], x["seleccion"], x["linea"])
            resultado = mercados.resultado(*clave, p["gl"], p["gv"], p)
            if resultado not in ("gana", "pierde"):
                continue
            salida.append({
                "fecha": p["fecha"], "liga": NOMBRE_DIVISION.get(division, division), "temporada": temporada,
                "partido_id": f"{division}{temporada}-{n}", "local": p["local"], "visitante": p["visitante"],
                "marcador": f"{p['gl']}-{p['gv']}", "mercado": x["mercado"], "seleccion": x["seleccion"], "linea": x["linea"],
                "pronostico": mercados.descripcion(*clave, p["local"], p["visitante"]),
                "estado": x["estado"], "principal": x["principal"], "ok3": x["ok3"],
                "prob": x["prob"], "base": x["base"], "lift": x["lift"], "puntuacion": x["puntuacion"],
                "prob_mercado": _prob_mercado(clave, p), "resultado": resultado,
            })
        jugados.append({"fecha_utc": _iso(p["fecha"]), "local_id": id_l, "visitante_id": id_v,
                        "goles_local": p["gl"], "goles_visitante": p["gv"],
                        **{col: p.get(col) for _, cl, cv in mercados.ESTADISTICAS.values() for col in (cl, cv)}})
    return salida


def ejecutar(divisiones: list[str], temporadas: list[str], cfg: dict, carpeta: Path = DIR_HISTORICOS) -> tuple[list[dict], list[str]]:
    resultados, faltan = [], []
    for division in divisiones:
        for temporada in temporadas:
            ruta = carpeta / f"{division}_{temporada}.csv"
            if not ruta.exists():
                faltan.append(ruta.name)
                continue
            resultados += simular_temporada(leer_csv(ruta), division, temporada, cfg)
    return resultados, faltan


def agrupar(filas: list[dict], clave) -> dict:
    grupos = defaultdict(list)
    for f in filas:
        grupos[clave(f)].append(f)
    return {k: resumen(v) for k, v in sorted(grupos.items(), key=lambda kv: str(kv[0]))}


def comparar_mercado(filas: list[dict]) -> dict:
    """Brier del modelo y del mercado (cuotas de cierre) sobre los mismos pronósticos."""
    con = [f for f in filas if f["prob_mercado"] is not None]
    if not con:
        return {"n": 0, "brier_modelo": None, "brier_mercado": None}
    brier = lambda clave: sum((f[clave] - (f["resultado"] == "gana")) ** 2 for f in con) / len(con)  # noqa: E731
    return {"n": len(con), "brier_modelo": brier("prob"), "brier_mercado": brier("prob_mercado")}


def variantes(filas: list[dict], cfg: dict) -> dict:
    salida = {"Oficial (filtros.json)": resumen([f for f in filas if cumple_variante(f, {}, cfg)])}
    for v in config.variantes():
        salida[v["nombre"]] = resumen([f for f in filas if cumple_variante(f, v, cfg)])
    return salida


def simular_tickets(filas: list[dict]) -> dict:
    """Los tickets que se habrían armado cada día con lo que pasa los filtros."""
    from .servicios.tickets import estrategias

    por_dia = defaultdict(list)
    for f in filas:
        if f["estado"] == "pasa":
            por_dia[f["fecha"]].append({**f, "id": None})
    salida = {}
    for e in estrategias():
        tickets = []
        for dia in sorted(por_dia):
            usados: set = set()
            for _ in range(e["max_por_dia"]):
                jugadas = armar(por_dia[dia], e, usados)
                if not jugadas:
                    break
                usados |= {j["partido_id"] for j in jugadas}
                prob = 1.0
                for j in jugadas:
                    prob *= j["prob"]
                tickets.append({"prob": prob, "acertado": all(j["resultado"] == "gana" for j in jugadas), "jugadas": len(jugadas)})
        n = len(tickets)
        salida[e["nombre"]] = {
            "n": n, "acertados": sum(t["acertado"] for t in tickets),
            "acierto": sum(t["acertado"] for t in tickets) / n if n else None,
            "prob_media": sum(t["prob"] for t in tickets) / n if n else None,
            "jugadas_media": sum(t["jugadas"] for t in tickets) / n if n else None,
        }
    return salida


__all__ = ["DIVISIONES", "DIR_HISTORICOS", "agrupar", "calibracion", "comparar_mercado", "configuracion", "ejecutar",
           "leer_csv", "resumen", "simular_temporada", "simular_tickets", "variantes"]
