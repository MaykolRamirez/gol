"""Base de datos SQLite de trabajo.

Es temporal: en cada ejecución se reconstruye desde los archivos de estado/ (ver persistencia.py)
y al terminar se vuelca de nuevo a ellos. Así el historial vive en el repositorio como texto.
"""
import sqlite3
from contextlib import contextmanager

from . import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS competiciones(
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL,
  pais TEXT,
  tipo TEXT NOT NULL DEFAULT 'abierta',
  grupo TEXT,
  confianza TEXT NOT NULL DEFAULT 'amarilla',
  calendario TEXT NOT NULL DEFAULT 'europeo',
  activa INTEGER NOT NULL DEFAULT 0,
  odds_api TEXT
);

CREATE TABLE IF NOT EXISTS partidos(
  id INTEGER PRIMARY KEY,
  competicion_id INTEGER NOT NULL,
  temporada INTEGER,
  fecha_utc TEXT NOT NULL,
  local_id INTEGER,
  local TEXT,
  visitante_id INTEGER,
  visitante TEXT,
  estado TEXT NOT NULL,
  goles_local INTEGER,
  goles_visitante INTEGER,
  arbitro TEXT,
  alineacion_confirmada INTEGER NOT NULL DEFAULT 0,
  actualizado TEXT
);
CREATE INDEX IF NOT EXISTS ix_partidos_fecha ON partidos(fecha_utc);
CREATE INDEX IF NOT EXISTS ix_partidos_comp ON partidos(competicion_id, estado);

CREATE TABLE IF NOT EXISTS cuotas(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  partido_id INTEGER NOT NULL,
  mercado TEXT NOT NULL,
  seleccion TEXT NOT NULL,
  linea REAL NOT NULL DEFAULT 0,
  cuota REAL NOT NULL,
  casa TEXT NOT NULL,
  fuente TEXT NOT NULL,
  tomada_en TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_cuotas ON cuotas(partido_id, mercado, seleccion, linea, casa);

CREATE TABLE IF NOT EXISTS analisis(
  partido_id INTEGER PRIMARY KEY,
  fecha TEXT NOT NULL,
  veredicto TEXT NOT NULL,
  capa INTEGER,
  motivo TEXT,
  lambda_local REAL,
  lambda_visitante REAL,
  version_filtros INTEGER
);

CREATE TABLE IF NOT EXISTS selecciones(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  partido_id INTEGER NOT NULL,
  mercado TEXT NOT NULL,
  seleccion TEXT NOT NULL,
  linea REAL NOT NULL DEFAULT 0,
  prob REAL,
  p_gana REAL,
  p_devuelve REAL,
  cuota REAL,
  casa TEXT,
  n_casas INTEGER,
  cuota_justa REAL,
  ventaja REAL,
  puntuacion REAL,
  estado TEXT NOT NULL,
  capa INTEGER,
  motivo TEXT,
  combinable INTEGER NOT NULL DEFAULT 0,
  version_filtros INTEGER,
  actualizada_en TEXT,
  resultado TEXT,
  UNIQUE(partido_id, mercado, seleccion, linea)
);

CREATE TABLE IF NOT EXISTS temporadas(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nombre TEXT NOT NULL,
  inicio TEXT NOT NULL,
  fin TEXT,
  bankroll_inicial REAL NOT NULL,
  activa INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS boletos(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  temporada_id INTEGER NOT NULL,
  tipo TEXT NOT NULL,
  stake REAL NOT NULL,
  cuota_total REAL NOT NULL,
  estado TEXT NOT NULL,
  estado_previo TEXT,
  ganancia REAL NOT NULL DEFAULT 0,
  version_filtros INTEGER,
  creado_en TEXT NOT NULL,
  bloqueado_en TEXT,
  liquidado_en TEXT,
  anulado_en TEXT,
  anulado_motivo TEXT
);

CREATE TABLE IF NOT EXISTS boleto_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  boleto_id INTEGER NOT NULL REFERENCES boletos(id),
  seleccion_id INTEGER,
  partido_id INTEGER NOT NULL,
  mercado TEXT NOT NULL,
  seleccion TEXT NOT NULL,
  linea REAL NOT NULL DEFAULT 0,
  cuota_tomada REAL NOT NULL,
  cuota_cierre REAL,
  cierre_calculado INTEGER NOT NULL DEFAULT 0,
  prob_modelo REAL,
  resultado TEXT
);

CREATE TABLE IF NOT EXISTS bankroll_mov(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  temporada_id INTEGER NOT NULL,
  fecha TEXT NOT NULL,
  tipo TEXT NOT NULL,
  monto REAL NOT NULL,
  saldo REAL NOT NULL,
  boleto_id INTEGER,
  detalle TEXT
);

CREATE TABLE IF NOT EXISTS config_historial(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fecha TEXT NOT NULL,
  huella TEXT NOT NULL,
  contenido TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cache_api(
  clave TEXT PRIMARY KEY,
  respuesta TEXT NOT NULL,
  guardado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS consumo_api(
  fecha TEXT NOT NULL,
  fuente TEXT NOT NULL,
  usadas INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(fecha, fuente)
);

CREATE TABLE IF NOT EXISTS eventos(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fecha TEXT NOT NULL,
  tipo TEXT NOT NULL,
  detalle TEXT
);

CREATE TABLE IF NOT EXISTS estado(
  clave TEXT PRIMARY KEY,
  valor TEXT
);
"""


def conectar() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    return con


@contextmanager
def tx():
    """Abre una conexión, confirma los cambios al salir o los deshace si hay error."""
    con = conectar()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


# Columnas añadidas después de la primera versión: se agregan solas a bases de datos ya creadas.
COLUMNAS_NUEVAS = [
    ("partidos", "marcador_manual", "INTEGER NOT NULL DEFAULT 0"),
    ("selecciones", "prob_mercado", "REAL"),
]


def iniciar() -> None:
    with tx() as c:
        c.executescript(ESQUEMA)
        for tabla, columna, tipo in COLUMNAS_NUEVAS:
            existentes = {r["name"] for r in c.execute(f"PRAGMA table_info({tabla})")}
            if columna not in existentes:
                c.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}")


def filas(c: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(r) for r in c.execute(sql, params).fetchall()]


def fila(c: sqlite3.Connection, sql: str, params: tuple = ()) -> dict | None:
    r = c.execute(sql, params).fetchone()
    return dict(r) if r else None


def leer_estado(c: sqlite3.Connection, clave: str, defecto: str | None = None) -> str | None:
    r = fila(c, "SELECT valor FROM estado WHERE clave=?", (clave,))
    return r["valor"] if r else defecto


def guardar_estado(c: sqlite3.Connection, clave: str, valor: str) -> None:
    c.execute(
        "INSERT INTO estado(clave, valor) VALUES(?, ?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
        (clave, valor),
    )
