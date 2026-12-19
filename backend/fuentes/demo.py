"""Fuente simulada para probar la web sin API.

Imita las respuestas de API-Football con equipos inventados: 12 equipos por
competición activa, un partido por equipo cada día, resultados simulados y
cuotas de cuatro casas ficticias con margen y ruido. Los datos son de ejemplo.
"""
import json
import math
import random
from datetime import datetime, timedelta, timezone

from .. import config, reloj
from ..motor.modelo_poisson import probabilidades

EQUIPOS = 12
PARTIDOS_POR_JORNADA = EQUIPOS // 2
DIAS_HISTORIAL = 16
CASAS = ["Casa Alfa", "Casa Beta", "Casa Gamma", "Casa Delta"]
PREFIJOS = ["Atlético", "Deportivo", "Real", "Sporting", "Unión", "Racing", "Club", "Juventud"]
NOMBRES = ["Norte", "Sur", "Oriente", "Poniente", "Andino", "Pacífico", "Central", "Costa",
           "Sierra", "Valle", "Puerto", "Llanura", "Río", "Monte", "Bahía", "Frontera"]
MEDIA_LOCAL, MEDIA_VISITANTE = 1.50, 1.15


def _rng(*partes) -> random.Random:
    return random.Random("|".join(str(p) for p in partes))


def _poisson(rng: random.Random, lam: float) -> int:
    limite, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limite:
            return k
        k += 1


class FuenteDemo:
    nombre = "demo"

    def __init__(self):
        self._equipos_cache = {}
        self._archivo = config.DIR_DATOS / "demo_estado.json"
        try:
            self._estado = json.loads(self._archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._estado = {"inicio_dia": {}}

    def _guardar_estado(self) -> None:
        self._archivo.parent.mkdir(parents=True, exist_ok=True)
        self._archivo.write_text(json.dumps(self._estado), encoding="utf-8")

    def _equipos(self, liga: int) -> list[dict]:
        if liga not in self._equipos_cache:
            rng = _rng("equipos", liga)
            nombres = [f"{a} {b}" for a in PREFIJOS for b in NOMBRES]
            rng.shuffle(nombres)
            self._equipos_cache[liga] = [
                {"id": liga * 100 + i, "nombre": nombres[i],
                 "ataque": math.exp(rng.gauss(0, 0.22)), "defensa": math.exp(rng.gauss(0, 0.18))}
                for i in range(EQUIPOS)
            ]
        return self._equipos_cache[liga]

    def _hoy(self) -> int:
        return reloj.hoy_local().toordinal()

    def _inicio_jornada(self, ordinal: int) -> datetime:
        clave = str(ordinal)
        if ordinal == self._hoy() and clave not in self._estado["inicio_dia"]:
            # Los partidos de hoy empiezan 45 minutos después de abrir la web por primera vez.
            self._estado["inicio_dia"][clave] = reloj.iso(reloj.ahora() + timedelta(minutes=45))
            self._guardar_estado()
        if clave in self._estado["inicio_dia"]:
            return reloj.leer(self._estado["inicio_dia"][clave])
        d = datetime.fromordinal(ordinal)
        return datetime(d.year, d.month, d.day, 17, 0, tzinfo=timezone.utc)

    def _jornada(self, liga: int, ordinal: int) -> list[tuple[int, int]]:
        rng = _rng("jornada", liga, ordinal)
        orden = list(range(EQUIPOS))
        rng.shuffle(orden)
        return [(orden[2 * k], orden[2 * k + 1]) for k in range(PARTIDOS_POR_JORNADA)]

    @staticmethod
    def _id(liga: int, ordinal: int, k: int) -> int:
        return liga * 10_000_000 + (ordinal % 100_000) * 100 + k

    def _decodificar(self, pid: int) -> tuple[int, int, int]:
        liga, corto, k = pid // 10_000_000, (pid // 100) % 100_000, pid % 100
        hoy = self._hoy()
        return liga, hoy - ((hoy - corto) % 100_000), k

    def _lambdas(self, liga: int, h: int, a: int) -> tuple[float, float]:
        eq = self._equipos(liga)
        return (MEDIA_LOCAL * eq[h]["ataque"] * eq[a]["defensa"],
                MEDIA_VISITANTE * eq[a]["ataque"] * eq[h]["defensa"])

    def _partido(self, liga: int, ordinal: int, k: int) -> dict:
        eq = self._equipos(liga)
        h, a = self._jornada(liga, ordinal)[k]
        pid = self._id(liga, ordinal, k)
        inicio = self._inicio_jornada(ordinal) + timedelta(minutes=10 * (k + PARTIDOS_POR_JORNADA * (liga % 7)))
        ahora = reloj.ahora()
        goles, estado = {"home": None, "away": None}, "NS"
        if ahora >= inicio + timedelta(minutes=115):
            lh, la = self._lambdas(liga, h, a)
            rng = _rng("goles", pid)
            goles, estado = {"home": _poisson(rng, lh), "away": _poisson(rng, la)}, "FT"
        elif ahora >= inicio:
            estado = "1H"
        return {
            "fixture": {"id": pid, "date": reloj.iso(inicio), "status": {"short": estado}, "referee": None},
            "league": {"id": liga, "season": None},
            "teams": {"home": {"id": eq[h]["id"], "name": eq[h]["nombre"]},
                      "away": {"id": eq[a]["id"], "name": eq[a]["nombre"]}},
            "goals": goles,
            "score": {"fulltime": goles},
        }

    # Misma interfaz que ApiFootball
    def partidos_temporada(self, liga: int, temporada: int) -> list[dict]:
        hoy = self._hoy()
        return [self._partido(liga, o, k) for o in range(hoy - DIAS_HISTORIAL, hoy + 1)
                for k in range(PARTIDOS_POR_JORNADA)]

    def partidos_por_ids(self, ids: list[int]) -> list[dict]:
        return [self._partido(*self._decodificar(i)) for i in ids]

    def cuotas(self, liga: int, temporada: int, fecha: str) -> list[dict]:
        return [self._cuotas_partido(liga, fx) for fx in self.partidos_temporada(liga, temporada)
                if fx["fixture"]["status"]["short"] == "NS" and fx["fixture"]["date"].startswith(fecha)]

    def alineacion(self, partido_id: int) -> bool:
        fx = self._partido(*self._decodificar(partido_id))
        return reloj.ahora() >= reloj.leer(fx["fixture"]["date"]) - timedelta(minutes=60)

    def _cuotas_partido(self, liga: int, fx: dict) -> dict:
        pid = fx["fixture"]["id"]
        _, ordinal, k = self._decodificar(pid)
        h, a = self._jornada(liga, ordinal)[k]
        p = probabilidades(*self._lambdas(liga, h, a))
        inicio = reloj.leer(fx["fixture"]["date"])
        tramo = int((inicio - reloj.ahora()).total_seconds() // 7200)

        def cond(clave):
            pg, pd = p[clave]
            return pg / (1 - pd) if pd < 1 else pg

        subgrupos = [
            ("Match Winner", [("Home", ("1X2", "local", 0.0)), ("Draw", ("1X2", "empate", 0.0)), ("Away", ("1X2", "visitante", 0.0))]),
            ("Home/Away", [("Home", ("DNB", "local", 0.0)), ("Away", ("DNB", "visitante", 0.0))]),
            ("Both Teams Score", [("Yes", ("AMBOS", "si", 0.0)), ("No", ("AMBOS", "no", 0.0))]),
        ] + [("Goals Over/Under", [(f"Over {L}", ("GOLES", "mas", L)), (f"Under {L}", ("GOLES", "menos", L))])
             for L in (1.5, 2.5, 3.5)]

        casas = []
        for ci, casa in enumerate(CASAS):
            rng = _rng("cuotas", pid, ci, tramo)
            margen = rng.uniform(0.045, 0.075)
            apuestas = {}
            for nombre, valores in subgrupos:
                probs = [cond(clave) * math.exp(rng.gauss(0, 0.04)) for _, clave in valores]
                total = sum(probs)
                for (etiqueta, _), q in zip(valores, probs):
                    q = q / total * (1 + margen)
                    apuestas.setdefault(nombre, []).append({"value": etiqueta, "odd": f"{max(1.01, 1 / q):.2f}"})
            casas.append({"id": ci + 1, "name": casa,
                          "bets": [{"id": i + 1, "name": n, "values": v} for i, (n, v) in enumerate(apuestas.items())]})
        return {"fixture": {"id": pid}, "bookmakers": casas}
