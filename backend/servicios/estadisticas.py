"""Descarga las estadísticas de cada partido y las empareja con los partidos guardados.

Los CSV de football-data.co.uk nombran a los equipos a su manera ("Man United", "Nott'm Forest")
y no traen los identificadores de football-data.org. El emparejamiento usa dos pistas:

1. Fechas: el equipo de verdad juega en la misma fecha (±1 día) en todos los partidos del CSV.
   Un equipo distinto coincide solo a veces.
2. Nombres parecidos, para desempatar.

Cada nombre del CSV se asigna a un solo equipo, y un partido solo se acepta si coinciden la
fecha, los dos equipos y, cuando ya se conoce, el marcador.
"""
from collections import defaultdict
from datetime import date, timedelta

from .. import config, reloj
from ..db import filas, tx
from ..fuentes.base import ErrorFuente
from ..fuentes.demo import FuenteDemo
from ..fuentes.football_data_uk import FootballDataUK
from .recolector import _parecido, temporada_para

COLUMNAS = ("corners_l", "corners_v", "faltas_l", "faltas_v", "amarillas_l", "amarillas_v", "rojas_l", "rojas_v",
            "tiros_l", "tiros_v", "tiros_puerta_l", "tiros_puerta_v", "goles_1t_l", "goles_1t_v",
            "cierre_local", "cierre_empate", "cierre_visitante", "cierre_mas25", "cierre_menos25")
PUNTAJE_MINIMO = 0.75  # por debajo no se confía en la asignación de un nombre


def fuente():
    return FuenteDemo() if config.MODO == "demo" else FootballDataUK()


def _dia(texto: str) -> date:
    return date.fromisoformat(texto[:10])


def emparejar_equipos(filas_csv: list[dict], partidos: list[dict]) -> dict[str, int]:
    """{nombre en el CSV: id del equipo}."""
    por_dia = defaultdict(list)
    for p in partidos:
        por_dia[_dia(p["fecha_utc"])].append(p)
    nombres_bd = {}
    for p in partidos:
        nombres_bd[p["local_id"]] = p["local"]
        nombres_bd[p["visitante_id"]] = p["visitante"]

    apariciones = defaultdict(int)
    coincidencias = defaultdict(lambda: defaultdict(int))
    for f in filas_csv:
        dia = _dia(f["fecha"])
        cercanos = [p for d in (dia - timedelta(days=1), dia, dia + timedelta(days=1)) for p in por_dia.get(d, [])]
        for nombre, rol in ((f["local"], "local_id"), (f["visitante"], "visitante_id")):
            apariciones[nombre] += 1
            for equipo in {p[rol] for p in cercanos}:
                coincidencias[nombre][equipo] += 1

    candidatos = []
    for nombre, por_equipo in coincidencias.items():
        for equipo, n in por_equipo.items():
            puntaje = n / apariciones[nombre] + 0.5 * _parecido(nombre, nombres_bd.get(equipo, ""))
            candidatos.append((puntaje, nombre, equipo))
    asignados, usados = {}, set()
    for puntaje, nombre, equipo in sorted(candidatos, reverse=True):
        if puntaje < PUNTAJE_MINIMO or nombre in asignados or equipo in usados:
            continue
        asignados[nombre] = equipo
        usados.add(equipo)
    return asignados


def emparejar_partidos(filas_csv: list[dict], partidos: list[dict]) -> list[tuple[int, dict]]:
    """[(partido_id, fila del CSV)] de los partidos que coinciden en fecha, equipos y marcador."""
    equipos = emparejar_equipos(filas_csv, partidos)
    por_cruce = defaultdict(list)
    for p in partidos:
        por_cruce[(p["local_id"], p["visitante_id"])].append(p)
    salida = []
    for f in filas_csv:
        cruce = (equipos.get(f["local"]), equipos.get(f["visitante"]))
        if None in cruce:
            continue
        dia = _dia(f["fecha"])
        for p in por_cruce.get(cruce, []):
            if abs((_dia(p["fecha_utc"]) - dia).days) > 1:
                continue
            if p["goles_local"] is not None and (p["goles_local"], p["goles_visitante"]) != (f["gl"], f["gv"]):
                continue  # mismo cruce, pero otro partido (o un dato erróneo): mejor no mezclar
            salida.append((p["id"], f))
            break
    return salida


def guardar(c, partido_id: int, f: dict) -> None:
    valores = [f.get(col) for col in COLUMNAS]
    c.execute(f"""INSERT INTO estadisticas(partido_id, {", ".join(COLUMNAS)}) VALUES(?{", ?" * len(COLUMNAS)})
                  ON CONFLICT(partido_id) DO UPDATE SET {", ".join(f"{col}=excluded.{col}" for col in COLUMNAS)}""",
              (partido_id, *valores))


def cargar(f=None) -> list[str]:
    """Descarga el CSV de cada competición activa con código "uk" y guarda lo que empareja."""
    f = f or fuente()
    avisos = []
    hoy = reloj.hoy_local()
    with tx() as c:
        comps = filas(c, "SELECT * FROM competiciones WHERE activa=1 AND uk IS NOT NULL")
    for comp in comps:
        temporada = temporada_para(comp["calendario"], hoy)
        try:
            filas_csv = f.estadisticas(comp["uk"], temporada)
        except ErrorFuente as e:
            avisos.append(f"{comp['nombre']}: {e}")
            continue
        with tx() as c:
            partidos = filas(c, """SELECT id, local_id, local, visitante_id, visitante, fecha_utc, goles_local, goles_visitante
                                   FROM partidos WHERE competicion_id=? AND temporada=?""", (comp["id"], temporada))
            pares = emparejar_partidos(filas_csv, partidos)
            for pid, fila in pares:
                guardar(c, pid, fila)
        if filas_csv and len(pares) < 0.9 * len(filas_csv):
            avisos.append(f"{comp['nombre']}: solo se emparejaron {len(pares)} de {len(filas_csv)} partidos con estadísticas")
    return avisos
