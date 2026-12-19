"""Escribe los JSON que lee la web (web/data/), uno por pantalla.

GitHub Pages solo sirve archivos: cada pantalla lee los suyos.
"""
import json
import shutil
from pathlib import Path

from . import config
from .servicios import archivo, consultas, mantenimiento, metricas, panel, predicciones, tickets

DIAS_PREDICCIONES = (7, 30)


def _escribir(ruta: Path, datos) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def todo(carpeta: Path | None = None) -> Path:
    carpeta = carpeta or config.DIR_WEB_DATOS
    shutil.rmtree(carpeta, ignore_errors=True)  # sin restos de ejecuciones anteriores
    _escribir(carpeta / "estado.json", consultas.estado())
    _escribir(carpeta / "panel.json", panel.construir())
    _escribir(carpeta / "competiciones.json", consultas.competiciones())
    for dias in DIAS_PREDICCIONES:
        _escribir(carpeta / f"predicciones_{dias}.json", predicciones.listar(dias))
    _escribir(carpeta / "tickets.json", tickets.listar())
    _escribir(carpeta / "rendimiento.json", metricas.calcular())
    _escribir(carpeta / "archivo.json", archivo.listar())
    _escribir(carpeta / "config.json", consultas.configuracion())
    for pid in consultas.ids_con_ficha():
        ficha = consultas.partido(pid)
        if ficha:
            _escribir(carpeta / "partidos" / f"{pid}.json", ficha)
    (carpeta / "pronosticos.csv").write_text(mantenimiento.exportar_pronosticos(), encoding="utf-8")
    (carpeta / "tickets.csv").write_text(mantenimiento.exportar_tickets(), encoding="utf-8")
    return carpeta
