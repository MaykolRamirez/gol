"""Frecuencia de cada suceso en la liga: la referencia para el lift.

Un pronóstico vale por lo que sabe más que "lo de siempre". Si en una liga hay más de 1.5 goles
en el 75 % de los partidos, acertar un "más de 1.5 goles" al 75 % no aporta nada. El lift es la
probabilidad del modelo menos esta frecuencia.

Se usa la frecuencia real de la temporada. Con pocos partidos jugados (inicio de temporada o una
copa) se usa la que da el modelo para un partido medio de esa liga.
"""
from . import conteo
from .mercados import ESTADISTICAS
from .modelo_poisson import probabilidades


def _goles(gl: int, gv: int, lineas) -> dict:
    salida = {
        ("1X2", "local", 0.0): gl > gv, ("1X2", "empate", 0.0): gl == gv, ("1X2", "visitante", 0.0): gl < gv,
        ("DC", "1X", 0.0): gl >= gv, ("DC", "X2", 0.0): gl <= gv, ("DC", "12", 0.0): gl != gv,
        ("AMBOS", "si", 0.0): gl > 0 and gv > 0, ("AMBOS", "no", 0.0): not (gl > 0 and gv > 0),
    }
    for linea in lineas:
        salida[("GOLES", "mas", float(linea))] = gl + gv > linea
        salida[("GOLES", "menos", float(linea))] = gl + gv < linea
    return salida


def frecuencias(marcadores: list[tuple[int, int]], totales: dict[str, list[float]], lineas: dict,
                min_partidos: int, medias_goles: tuple[float, float], modelos_conteo: dict) -> dict:
    """{(mercado, seleccion, linea): frecuencia en la liga}.

    marcadores: goles de cada partido jugado. totales: {mercado: [total de cada partido]}.
    medias_goles y modelos_conteo dan la frecuencia "de modelo" cuando hay pocos datos."""
    salida = {}
    lineas_goles = lineas.get("GOLES", [])
    if len(marcadores) >= min_partidos:
        conteos = {}
        for gl, gv in marcadores:
            for clave, cumple in _goles(gl, gv, lineas_goles).items():
                conteos[clave] = conteos.get(clave, 0) + cumple
        salida.update({k: v / len(marcadores) for k, v in conteos.items()})
    else:
        salida.update(probabilidades(*medias_goles, lineas_goles))

    for mercado in ESTADISTICAS:
        datos = [t for t in totales.get(mercado, []) if t is not None]
        for linea in lineas.get(mercado, []):
            if len(datos) >= min_partidos:
                p = sum(t > linea for t in datos) / len(datos)
            elif mercado in modelos_conteo:
                m = modelos_conteo[mercado]
                p = conteo.prob_mas(conteo.distribucion_total(m.media_local, m.media_visitante, m.r), linea)
            else:
                continue
            salida[(mercado, "mas", float(linea))] = p
            salida[(mercado, "menos", float(linea))] = 1 - p
    return salida
