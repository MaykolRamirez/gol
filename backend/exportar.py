"""Escribe los JSON que lee la web (web/data/), uno por pantalla.

GitHub Pages solo sirve archivos: cada antigua ruta /api del servidor local es ahora un archivo.
"""
import json
import shutil
from pathlib import Path

from . import config
from .db import leer_estado, tx
from .servicios import boletos, consultas, mantenimiento, metricas, panel, predicciones

DIAS_PREDICCIONES = (7, 30, 90)


def _escribir(ruta: Path, datos) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _panel() -> dict:
    """La pantalla Hoy, con el motivo de cada jugada que no recibió boleto automático."""
    datos = panel.construir()
    with tx() as c:
        motivos = json.loads(leer_estado(c, "auto_motivos", "{}") or "{}")
    tarjetas = datos["simples"] + datos["esperando_pareja"] + (datos["doble"]["selecciones"] if datos["doble"] else [])
    for t in tarjetas:
        t["motivo_auto"] = motivos.get(str(t["id"]))
    return datos


def todo(carpeta: Path | None = None) -> Path:
    carpeta = carpeta or config.DIR_WEB_DATOS
    shutil.rmtree(carpeta, ignore_errors=True)  # sin restos de ejecuciones anteriores
    _escribir(carpeta / "estado.json", consultas.estado())
    _escribir(carpeta / "panel.json", _panel())
    _escribir(carpeta / "competiciones.json", consultas.competiciones())
    for dias in DIAS_PREDICCIONES:
        _escribir(carpeta / f"predicciones_{dias}.json", predicciones.listar(dias))
    _escribir(carpeta / "boletos.json", boletos.listar(limite=1000))
    _escribir(carpeta / "rendimiento.json", metricas.calcular())
    _escribir(carpeta / "config.json", consultas.configuracion())
    for pid in consultas.ids_con_ficha():
        ficha = consultas.partido(pid)
        if ficha:
            _escribir(carpeta / "partidos" / f"{pid}.json", ficha)
    (carpeta / "historial.csv").write_text(mantenimiento.exportar_csv(), encoding="utf-8")
    return carpeta
