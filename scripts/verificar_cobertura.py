"""Revisa qué datos te dan tus claves para cada competición activa.

Uso, desde la carpeta del proyecto y con tus claves en el archivo .env:
    uv run python scripts/verificar_cobertura.py

- football-data.org: 1 consulta por competición. Las respuestas quedan guardadas y la web las reutiliza.
- football-data.co.uk: 1 descarga del CSV de estadísticas por liga (sin clave).
- API-Football: 2 consultas por competición (solo si FUENTE_PARTIDOS=api_football).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import config, db, reloj  # noqa: E402
from backend.fuentes.api_football import ApiFootball  # noqa: E402
from backend.fuentes.base import ErrorFuente, SinPresupuesto, usadas_hoy  # noqa: E402
from backend.fuentes.football_data import FootballData  # noqa: E402
from backend.fuentes.football_data_uk import FootballDataUK  # noqa: E402
from backend.servicios.recolector import temporada_para  # noqa: E402

MARCA = {True: "sí", False: "no", None: "?"}


def resumen_partidos(partidos: list[dict]) -> str:
    jugados = sum(1 for p in partidos if p["fixture"]["status"]["short"] in ("FT", "AET", "PEN"))
    proximos = sum(1 for p in partidos if p["fixture"]["status"]["short"] == "NS")
    return f"{len(partidos)} partidos ({jugados} jugados, {proximos} por jugar)"


def revisar_football_data(activas: list[dict]) -> None:
    if not config.FOOTBALL_DATA_KEY:
        print("Falta FOOTBALL_DATA_KEY en el archivo .env. Regístrate gratis en https://www.football-data.org/client/register\n")
        return
    api = FootballData(config.FOOTBALL_DATA_KEY)
    hoy = reloj.hoy_local()
    print("PARTIDOS · football-data.org (unos 7 segundos entre consultas)\n")
    for comp in activas:
        temporada = temporada_para(comp.get("calendario", "europeo"), hoy)
        print(f"- {comp['nombre']} ({comp['pais']}) · temporada {temporada}")
        if not comp.get("football_data"):
            print("  NO: football-data.org no la incluye gratis. Queda en pausa hasta tener otra fuente.\n")
            continue
        try:
            partidos = api.partidos_temporada(comp["id"], temporada)
        except (ErrorFuente, SinPresupuesto) as e:
            print(f"  NO: {e}\n")
            continue
        print(f"  OK: {resumen_partidos(partidos)}\n")


def revisar_api_football(activas: list[dict]) -> None:
    if not config.API_FOOTBALL_KEY:
        print("Falta API_FOOTBALL_KEY en el archivo .env.\n")
        return
    api = ApiFootball(config.API_FOOTBALL_KEY, config.API_FOOTBALL_LIMITE_DIARIO, config.API_FOOTBALL_RESERVA)
    hoy = reloj.hoy_local()
    print("PARTIDOS · API-Football (7 segundos entre consultas)\n")
    for comp in activas:
        temporada = temporada_para(comp.get("calendario", "europeo"), hoy)
        print(f"- {comp['nombre']} ({comp['pais']}) · id {comp['id']} · temporada {temporada}")
        try:
            datos = api._get("/leagues", {"id": comp["id"]}, ttl_minutos=1440)["response"]
            if datos:
                info = datos[0]
                print(f"  Nombre en la API: {info['league']['name']} ({info['country']['name']})")
                s = next((x for x in info.get("seasons", []) if x["year"] == temporada), None)
                if s:
                    fx = s.get("coverage", {}).get("fixtures", {})
                    print(f"  Cobertura: estadísticas {MARCA[fx.get('statistics_fixtures')]} · alineaciones "
                          f"{MARCA[fx.get('lineups')]}")
            partidos = api.partidos_temporada(comp["id"], temporada)
            print(f"  OK: {resumen_partidos(partidos)}\n")
        except (ErrorFuente, SinPresupuesto) as e:
            print(f"  NO: {e}\n")
    print(f"Consultas usadas hoy en API-Football: {usadas_hoy('api_football')} de {config.API_FOOTBALL_LIMITE_DIARIO}.\n")


def revisar_estadisticas(activas: list[dict]) -> None:
    print("ESTADÍSTICAS · football-data.co.uk (sin clave; 1 descarga por liga)\n")
    hoy = reloj.hoy_local()
    fuente = FootballDataUK()
    for comp in activas:
        if not comp.get("uk"):
            print(f"- {comp['nombre']}: sin estadísticas (solo resultado, goles y ambos marcan)")
            continue
        try:
            filas = fuente.estadisticas(comp["uk"], temporada_para(comp.get("calendario", "europeo"), hoy))
        except ErrorFuente as e:
            print(f"- {comp['nombre']}: NO, {e}")
            continue
        print(f"- {comp['nombre']}: OK, {len(filas)} partidos con córners, faltas, tarjetas y tiros")
    print()

def main() -> None:
    db.iniciar()
    activas = [c for c in config.competiciones() if c.get("activa")]
    print(f"Modo: {config.MODO} · fuente de partidos: {config.FUENTE_PARTIDOS} · {len(activas)} competiciones activas\n")
    if config.FUENTE_PARTIDOS == "football_data":
        revisar_football_data(activas)
    else:
        revisar_api_football(activas)
    revisar_estadisticas(activas)


if __name__ == "__main__":
    main()
