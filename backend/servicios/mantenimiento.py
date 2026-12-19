"""Limpieza de datos pesados, temporadas y exportación.

No hay copias de seguridad propias: el historial vive en estado/ dentro del repositorio, así que
cada versión anterior está en el historial de git.
"""
import csv
import io
from datetime import timedelta

from .. import reloj
from ..db import filas, guardar_estado, leer_estado, tx
from . import boletos, eventos


def limpieza() -> None:
    """Borra solo datos pesados que se pueden volver a descargar. Los boletos nunca se tocan."""
    ahora = reloj.ahora()
    with tx() as c:
        c.execute("DELETE FROM cache_api WHERE guardado_en<?", (reloj.iso(ahora - timedelta(days=7)),))
        # De cada cuota vieja se guardan la primera (apertura) y la última (cierre).
        c.execute("""DELETE FROM cuotas WHERE tomada_en<? AND fuente!='manual'
                       AND id NOT IN (SELECT MIN(id) FROM cuotas GROUP BY partido_id, mercado, seleccion, linea, casa)
                       AND id NOT IN (SELECT MAX(id) FROM cuotas GROUP BY partido_id, mercado, seleccion, linea, casa)""",
                  (reloj.iso(ahora - timedelta(days=90)),))
        c.execute("DELETE FROM consumo_api WHERE fecha<?", ((ahora - timedelta(days=60)).strftime("%Y-%m-%d"),))


def tareas_diarias() -> None:
    with tx() as c:
        ultima = leer_estado(c, "ultima_limpieza")
    hoy = reloj.hoy_local().isoformat()
    if ultima != hoy:
        limpieza()
        with tx() as c:
            guardar_estado(c, "ultima_limpieza", hoy)


def nueva_temporada(nombre: str) -> dict:
    nombre = (nombre or "").strip()
    if not nombre:
        raise boletos.ErrorBoleto("Escribe un nombre para la nueva temporada.")
    with tx() as c:
        t = boletos.crear_temporada(c, nombre)
        eventos.registrar(c, "temporada", f"Nueva temporada: {nombre}")
    return t


def exportar_csv() -> str:
    with tx() as c:
        datos = filas(c, """
            SELECT b.id AS boleto, t.nombre AS temporada, b.tipo, b.estado, b.estado_previo, b.stake, b.cuota_total,
                   b.ganancia, b.version_filtros, b.creado_en, b.bloqueado_en, b.liquidado_en, b.anulado_motivo,
                   co.nombre AS competicion, p.fecha_utc AS inicio_partido, p.local, p.visitante,
                   p.goles_local, p.goles_visitante, bi.mercado, bi.seleccion, bi.linea, bi.cuota_tomada,
                   bi.cuota_cierre, bi.prob_modelo, bi.resultado
            FROM boletos b JOIN boleto_items bi ON bi.boleto_id=b.id JOIN partidos p ON p.id=bi.partido_id
            LEFT JOIN competiciones co ON co.id=p.competicion_id LEFT JOIN temporadas t ON t.id=b.temporada_id
            ORDER BY b.id, bi.id""")
    salida = io.StringIO()
    if datos:
        escritor = csv.DictWriter(salida, fieldnames=list(datos[0].keys()))
        escritor.writeheader()
        escritor.writerows(datos)
    else:
        salida.write("sin boletos todavía\n")
    return "﻿" + salida.getvalue()
