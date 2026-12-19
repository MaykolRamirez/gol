"""Historial permanente en archivos de texto.

GitHub Actions no guarda nada entre una ejecución y otra, así que el historial vive en el
repositorio: una tabla por archivo JSONL en estado/ (una fila por línea, siempre en el mismo
orden). Cada ejecución:

    cargar()   → reconstruye la base de datos SQLite de trabajo desde estado/
    ...        → el ciclo de siempre (partidos, estadísticas, análisis, tickets)
    guardar()  → vuelca la base de datos a estado/ y el bot hace commit

Al ser texto ordenado, cada commit muestra exactamente qué cambió (un ticket nuevo, un resultado...).

La caché de respuestas de las APIs no va al repositorio (son datos de terceros y se pueden volver
a pedir): se guarda en datos/ y GitHub Actions la conserva entre ejecuciones con actions/cache.
"""
import json
import sqlite3
from pathlib import Path

from . import config, db

# Tablas que se guardan, con el orden de sus filas (para que los archivos no cambien sin motivo).
TABLAS = {
    "competiciones": "id",
    "partidos": "id",
    "estadisticas": "partido_id",
    "analisis": "partido_id",
    "pronosticos": "id",
    "tickets": "id",
    "ticket_items": "id",
    "config_historial": "id",
    "consumo_api": "fecha, fuente",
    "eventos": "id",
    "estado": "clave",
    # Archivo de la Temporada 1 (con cuotas): no cambia más.
    "selecciones": "id",
    "temporadas": "id",
    "boletos": "id",
    "boleto_items": "id",
    "bankroll_mov": "id",
}
# Tablas de versiones anteriores: su archivo se borra de estado/ (sigue en el historial de git).
OBSOLETAS = ("cuotas",)

# Marcas de hora que cambian en cada ejecución aunque el dato no cambie. Nadie las lee, así que
# se guardan con un valor fijo: si no, cada commit reescribiría miles de líneas.
VOLATILES = {
    "partidos": {"actualizado": None},
    "selecciones": {"actualizada_en": None},
    "pronosticos": {"actualizado_en": None},
    "analisis": {"fecha": ""},
}


def _archivo(tabla: str, carpeta: Path) -> Path:
    return carpeta / f"{tabla}.jsonl"


def _leer_jsonl(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    with open(ruta, encoding="utf-8") as fh:
        return [json.loads(linea) for linea in fh if linea.strip()]


def _escribir_jsonl(ruta: Path, filas: list[dict]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    texto = "".join(json.dumps(f, ensure_ascii=False, separators=(",", ":")) + "\n" for f in filas)
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(texto, encoding="utf-8", newline="\n")
    temporal.replace(ruta)  # nunca queda un archivo a medio escribir


def _insertar(c: sqlite3.Connection, tabla: str, filas: list[dict]) -> None:
    columnas = {r["name"] for r in c.execute(f"PRAGMA table_info({tabla})")}
    for f in filas:
        datos = {k: v for k, v in f.items() if k in columnas}
        if not datos:
            continue
        nombres = ",".join(datos)
        marcas = ",".join("?" * len(datos))
        c.execute(f"INSERT OR REPLACE INTO {tabla}({nombres}) VALUES({marcas})", tuple(datos.values()))


def cargar(carpeta: Path | None = None) -> None:
    """Borra la base de datos de trabajo y la reconstruye desde los archivos de estado/."""
    carpeta = carpeta or config.DIR_ESTADO
    for sufijo in ("", "-wal", "-shm"):
        Path(f"{config.DB_PATH}{sufijo}").unlink(missing_ok=True)
    db.iniciar()
    with db.tx() as c:
        for tabla in TABLAS:
            _insertar(c, tabla, _leer_jsonl(_archivo(tabla, carpeta)))
        _insertar(c, "cache_api", _leer_jsonl(config.ARCHIVO_CACHE))


def guardar(carpeta: Path | None = None) -> None:
    """Vuelca la base de datos de trabajo a los archivos de estado/ (y la caché a datos/)."""
    carpeta = carpeta or config.DIR_ESTADO
    with db.tx() as c:
        for tabla, orden in TABLAS.items():
            filas = db.filas(c, f"SELECT * FROM {tabla} ORDER BY {orden}")
            fijos = VOLATILES.get(tabla, {})
            if fijos:
                filas = [{**f, **fijos} for f in filas]
            _escribir_jsonl(_archivo(tabla, carpeta), filas)
        for tabla in OBSOLETAS:
            _archivo(tabla, carpeta).unlink(missing_ok=True)
        _escribir_jsonl(config.ARCHIVO_CACHE, db.filas(c, "SELECT * FROM cache_api ORDER BY clave"))


def importar_bd(ruta_bd: Path, carpeta: Path | None = None) -> None:
    """Pasa una base de datos de la versión local (datos/laboratorio.db) a archivos de estado/."""
    origen = sqlite3.connect(f"file:{Path(ruta_bd).as_posix()}?mode=ro", uri=True)
    destino = sqlite3.connect(config.DB_PATH)
    try:
        origen.backup(destino)
    finally:
        destino.close()
        origen.close()
    db.iniciar()  # añade las columnas nuevas si la base de datos es de una versión anterior
    guardar(carpeta)
