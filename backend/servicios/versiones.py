"""Versión de los filtros: cada cambio en config/filtros.json, tickets.json o variantes.json crea una versión nueva.

Cada pronóstico y cada ticket guardan la versión con la que se generaron, para comparar antes y
después de un ajuste.
"""
import hashlib
import json

from .. import config, reloj
from ..db import fila, tx
from . import eventos


def registrar_si_cambio() -> int:
    contenido = json.dumps({"filtros": config.filtros(), "tickets": config.tickets(), "variantes": config.variantes()},
                           sort_keys=True, ensure_ascii=False)
    huella = hashlib.sha1(contenido.encode("utf-8")).hexdigest()[:12]
    with tx() as c:
        ultima = fila(c, "SELECT id, huella FROM config_historial ORDER BY id DESC LIMIT 1")
        if ultima and ultima["huella"] == huella:
            return ultima["id"]
        cur = c.execute("INSERT INTO config_historial(fecha, huella, contenido) VALUES(?, ?, ?)", (reloj.iso(), huella, contenido))
        eventos.registrar(c, "version", f"Nueva versión de filtros #{cur.lastrowid} ({config.filtros().get('version', '')})")
        return cur.lastrowid


def actual(c) -> int | None:
    r = fila(c, "SELECT id FROM config_historial ORDER BY id DESC LIMIT 1")
    return r["id"] if r else None
