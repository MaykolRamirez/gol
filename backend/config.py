"""Configuración general: variables de entorno (o el archivo .env en local) y los JSON de config/.

En GitHub Actions las claves llegan como secretos del repositorio (variables de entorno).
En local se pueden poner en un archivo .env, que nunca se sube al repositorio.
"""
import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DIR_CONFIG = RAIZ / "config"
DIR_DATOS = RAIZ / "datos"  # archivos de trabajo que no se suben (base de datos temporal, caché)
DIR_WEB_DATOS = RAIZ / "web" / "data"  # JSON que publica GitHub Pages


def _cargar_env() -> None:
    ruta = RAIZ / ".env"
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


_cargar_env()

API_FOOTBALL_KEY = os.getenv("API_FOOTBALL_KEY", "").strip()
API_FOOTBALL_LIMITE_DIARIO = int(os.getenv("API_FOOTBALL_LIMITE_DIARIO") or "100")
API_FOOTBALL_RESERVA = int(os.getenv("API_FOOTBALL_RESERVA") or "10")
FOOTBALL_DATA_KEY = os.getenv("FOOTBALL_DATA_KEY", "").strip()
ODDS_API_KEY = os.getenv("ODDS_API_KEY", "").strip()

# De dónde salen los partidos en modo real: football_data (gratis, temporada actual) o api_football.
_fuente = os.getenv("FUENTE_PARTIDOS", "").strip().lower()
FUENTE_PARTIDOS = _fuente if _fuente in ("football_data", "api_football") else (
    "football_data" if FOOTBALL_DATA_KEY or not API_FOOTBALL_KEY else "api_football")
ODDS_API_LIMITE_DIARIO = int(os.getenv("ODDS_API_LIMITE_DIARIO") or "8")  # solo hasta conocer los créditos restantes
ODDS_API_DIA_RENOVACION = min(28, max(1, int(os.getenv("ODDS_API_DIA_RENOVACION") or "1")))

_modo = os.getenv("MODO", "").strip().lower()
MODO = _modo if _modo in ("demo", "real") else ("real" if API_FOOTBALL_KEY or FOOTBALL_DATA_KEY else "demo")

ZONA_HORARIA_UTC = float(os.getenv("ZONA_HORARIA_UTC") or "-5")

# Repositorio de GitHub ("usuario/repo"). La web lo usa para enlazar a las acciones manuales.
REPOSITORIO = os.getenv("GITHUB_REPOSITORY", "").strip()

# Historial permanente: archivos de texto (JSONL) que se guardan en el repositorio. La base de
# datos SQLite se reconstruye desde ellos en cada ejecución y no se sube.
# El modo demo usa su propia carpeta (no se sube) para no mezclarse con el historial real.
DIR_ESTADO = RAIZ / "estado" if MODO == "real" else DIR_DATOS / "estado_demo"
DB_PATH = DIR_DATOS / ("laboratorio_demo.db" if MODO == "demo" else "laboratorio.db")
ARCHIVO_CACHE = DIR_DATOS / ("cache_api_demo.jsonl" if MODO == "demo" else "cache_api.jsonl")


def texto_config(nombre: str) -> str:
    return (DIR_CONFIG / nombre).read_text(encoding="utf-8")


def cargar_json(nombre: str) -> dict:
    return json.loads(texto_config(nombre))


def competiciones() -> list[dict]:
    return cargar_json("competiciones.json")["competiciones"]


def filtros() -> dict:
    return cargar_json("filtros.json")


def bankroll() -> dict:
    return cargar_json("bankroll.json")
