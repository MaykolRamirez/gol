"""Registro de lo que pasa en la web (liquidaciones, avisos, cambios de versión)."""
from .. import reloj
from ..db import filas


def registrar(c, tipo: str, detalle: str) -> None:
    c.execute("INSERT INTO eventos(fecha, tipo, detalle) VALUES(?, ?, ?)", (reloj.iso(), tipo, detalle))


def desde(c, fecha_iso: str, tipos: tuple[str, ...]) -> list[dict]:
    marcas = ",".join("?" * len(tipos))
    return filas(c, f"SELECT * FROM eventos WHERE fecha>? AND tipo IN ({marcas}) ORDER BY id", (fecha_iso, *tipos))
