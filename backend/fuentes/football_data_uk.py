"""Estadísticas de cada partido desde football-data.co.uk (gratis, sin clave).

Un CSV por liga y temporada con, para cada partido jugado: goles (también al descanso),
córners, faltas, tarjetas, tiros, tiros a puerta y las cuotas de cierre del mercado. Lo
actualizan unas dos veces por semana, así que las estadísticas llegan con 1 a 3 días de retraso.

Las cuotas de cierre solo se guardan como referencia: el modelo no las usa para pronosticar.
"""
import csv
from datetime import datetime

import httpx

from .base import SSL_CONTEXTO, ErrorFuente, cache_guardar, cache_leer, registrar_uso

BASE = "https://www.football-data.co.uk/mmz4281"
TTL_MINUTOS = 720  # el archivo cambia un par de veces por semana: dos descargas al día bastan

# columna del CSV -> nombre en la tabla estadisticas
COLUMNAS = {
    "HC": "corners_l", "AC": "corners_v",
    "HF": "faltas_l", "AF": "faltas_v",
    "HY": "amarillas_l", "AY": "amarillas_v",
    "HR": "rojas_l", "AR": "rojas_v",
    "HS": "tiros_l", "AS": "tiros_v",
    "HST": "tiros_puerta_l", "AST": "tiros_puerta_v",
    "HTHG": "goles_1t_l", "HTAG": "goles_1t_v",
}
# Cuotas de cierre: promedio del mercado, o Pinnacle, o Bet365 (la primera que exista).
CIERRE = {
    "cierre_local": ("AvgCH", "PSCH", "B365CH"),
    "cierre_empate": ("AvgCD", "PSCD", "B365CD"),
    "cierre_visitante": ("AvgCA", "PSCA", "B365CA"),
    "cierre_mas25": ("AvgC>2.5", "PC>2.5", "B365C>2.5"),
    "cierre_menos25": ("AvgC<2.5", "PC<2.5", "B365C<2.5"),
}


def codigo_temporada(temporada: int) -> str:
    """2025 -> "2526" (temporada 2025/26)."""
    return f"{temporada % 100:02d}{(temporada + 1) % 100:02d}"


def _entero(valor) -> int | None:
    try:
        return int(float(valor))
    except (TypeError, ValueError):
        return None


def _cuota(valor) -> float | None:
    try:
        x = float(valor)
    except (TypeError, ValueError):
        return None
    return x if x > 1.0 else None


def _fecha(texto: str) -> str | None:
    for formato in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(texto.strip(), formato).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def leer_csv(texto: str) -> list[dict]:
    """Filas con fecha, equipos, goles y estadísticas. Solo partidos ya jugados."""
    salida = []
    for f in csv.DictReader(texto.lstrip("﻿").splitlines()):
        fecha = _fecha(f.get("Date") or "")
        local, visitante = (f.get("HomeTeam") or "").strip(), (f.get("AwayTeam") or "").strip()
        gl, gv = _entero(f.get("FTHG")), _entero(f.get("FTAG"))
        if not (fecha and local and visitante) or gl is None or gv is None:
            continue
        fila = {"fecha": fecha, "local": local, "visitante": visitante, "gl": gl, "gv": gv}
        fila.update({destino: _entero(f.get(origen)) for origen, destino in COLUMNAS.items()})
        for destino, opciones in CIERRE.items():
            fila[destino] = next((q for q in (_cuota(f.get(o)) for o in opciones) if q), None)
        salida.append(fila)
    return salida


def _decodificar(contenido: bytes) -> str:
    try:
        return contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        return contenido.decode("latin-1")  # archivos antiguos


class FootballDataUK:
    nombre = "football_data_uk"

    def estadisticas(self, codigo: str, temporada: int) -> list[dict]:
        clave = f"uk:{codigo}:{temporada}"
        datos = cache_leer(clave, TTL_MINUTOS)
        if datos is not None:
            return datos
        url = f"{BASE}/{codigo_temporada(temporada)}/{codigo}.csv"
        try:
            r = httpx.get(url, timeout=60, verify=SSL_CONTEXTO, follow_redirects=True,
                          headers={"User-Agent": "laboratorio-pronosticos (proyecto personal sin fines de lucro)"})
        except httpx.HTTPError as e:
            raise ErrorFuente(f"no se pudo conectar con football-data.co.uk ({e})") from e
        registrar_uso(self.nombre)
        if r.status_code == 404:
            raise ErrorFuente(f"football-data.co.uk todavía no publica {codigo} {codigo_temporada(temporada)}")
        if r.status_code != 200:
            raise ErrorFuente(f"football-data.co.uk respondió HTTP {r.status_code}")
        datos = leer_csv(_decodificar(r.content))
        cache_guardar(clave, datos)
        return datos
