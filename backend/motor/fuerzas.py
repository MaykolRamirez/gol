"""Fuerza de ataque y defensa de cada equipo a partir de sus partidos jugados.

Se separa local y visitante, los partidos recientes pesan más (vida media) y se
suaviza hacia la media de la liga para que pocos partidos no engañen.
"""
from collections import defaultdict
from datetime import datetime

from .. import reloj


class Modelo:
    def __init__(self, partidos: list[dict], referencia: datetime, vida_media_dias: float = 90, suavizado: float = 3):
        self.k = suavizado
        self.agg = defaultdict(lambda: {"wh": 0.0, "gfh": 0.0, "gch": 0.0, "wa": 0.0, "gfa": 0.0, "gca": 0.0, "n": 0})
        self.historial = defaultdict(list)
        suma_w = suma_l = suma_v = 0.0
        for p in sorted(partidos, key=lambda x: x["fecha_utc"]):
            dias = (referencia - reloj.leer(p["fecha_utc"])).total_seconds() / 86400
            if dias < 0:
                continue
            w = 0.5 ** (dias / vida_media_dias)
            gl, gv = p["goles_local"], p["goles_visitante"]
            suma_w += w
            suma_l += w * gl
            suma_v += w * gv
            loc = self.agg[p["local_id"]]
            loc["wh"] += w
            loc["gfh"] += w * gl
            loc["gch"] += w * gv
            loc["n"] += 1
            vis = self.agg[p["visitante_id"]]
            vis["wa"] += w
            vis["gfa"] += w * gv
            vis["gca"] += w * gl
            vis["n"] += 1
            self.historial[p["local_id"]].append((gl, gv))
            self.historial[p["visitante_id"]].append((gv, gl))
        self.media_local = max(0.3, suma_l / suma_w) if suma_w else 1.45
        self.media_visitante = max(0.3, suma_v / suma_w) if suma_w else 1.15

    def _ratio(self, goles: float, peso: float, media: float) -> float:
        return ((goles + self.k * media) / (peso + self.k)) / media

    def lambdas(self, local_id: int, visitante_id: int) -> tuple[float, float]:
        loc, vis = self.agg[local_id], self.agg[visitante_id]
        ataque_local = self._ratio(loc["gfh"], loc["wh"], self.media_local)
        defensa_visit = self._ratio(vis["gca"], vis["wa"], self.media_local)
        ataque_visit = self._ratio(vis["gfa"], vis["wa"], self.media_visitante)
        defensa_local = self._ratio(loc["gch"], loc["wh"], self.media_visitante)
        return (
            self.media_local * ataque_local * defensa_visit,
            self.media_visitante * ataque_visit * defensa_local,
        )

    def n(self, equipo_id: int) -> int:
        return self.agg[equipo_id]["n"] if equipo_id in self.agg else 0

    def ultimos(self, equipo_id: int, cantidad: int = 10) -> list[tuple[int, int]]:
        """Últimos partidos del equipo como (goles a favor, goles en contra)."""
        return self.historial.get(equipo_id, [])[-cantidad:]


class ModeloConjunto:
    """Modelo para copas (Champions y similares): usa todos los partidos guardados de cada equipo.

    En una copa cada equipo juega pocos partidos, así que se suman sus partidos de liga.
    Las fuerzas se ajustan a la vez para todos los equipos (método iterativo de Poisson),
    y los cruces entre ligas de la propia copa calibran qué liga es más fuerte: ganar
    mucho en una liga débil no vale lo mismo que en una fuerte.
    Tiene la misma interfaz que Modelo.
    """

    def __init__(self, partidos: list[dict], referencia: datetime, vida_media_dias: float = 90,
                 suavizado: float = 3, iteraciones: int = 50, competicion_id: int | None = None,
                 peso_otras: float = 0.6):
        """competicion_id: la copa que se analiza. Sus propios partidos pesan 1 y los de
        otras competiciones (la liga de cada equipo) pesan peso_otras, porque un equipo
        puede plantear distinto cada torneo."""
        self.historial = defaultdict(list)
        self.conteo = defaultdict(int)
        datos = []
        for p in sorted(partidos, key=lambda x: x["fecha_utc"]):
            dias = (referencia - reloj.leer(p["fecha_utc"])).total_seconds() / 86400
            if dias < 0:
                continue
            w = 0.5 ** (dias / vida_media_dias)
            if competicion_id is not None and p.get("competicion_id") != competicion_id:
                w *= peso_otras
            gl, gv = p["goles_local"], p["goles_visitante"]
            datos.append((w, p["local_id"], p["visitante_id"], gl, gv))
            self.historial[p["local_id"]].append((gl, gv))
            self.historial[p["visitante_id"]].append((gv, gl))
            self.conteo[p["local_id"]] += 1
            self.conteo[p["visitante_id"]] += 1

        suma_w = sum(d[0] for d in datos)
        goles_l = sum(d[0] * d[3] for d in datos)
        goles_v = sum(d[0] * d[4] for d in datos)
        self.media = (goles_l + goles_v) / (2 * suma_w) if suma_w else 1.3
        self.factor_local = (goles_l / suma_w / self.media) if suma_w else 1.1
        self.factor_visit = (goles_v / suma_w / self.media) if suma_w else 0.9
        self.ataque = defaultdict(lambda: 1.0)
        self.defensa = defaultdict(lambda: 1.0)
        previo = suavizado * self.media  # pseudo-partidos que empujan hacia el promedio

        for _ in range(iteraciones):
            num, den = defaultdict(float), defaultdict(float)
            for w, h, a, gh, ga in datos:
                num[h] += w * gh
                den[h] += w * self.media * self.factor_local * self.defensa[a]
                num[a] += w * ga
                den[a] += w * self.media * self.factor_visit * self.defensa[h]
            for t in num:
                self.ataque[t] = (num[t] + previo) / (den[t] + previo)
            num, den = defaultdict(float), defaultdict(float)
            for w, h, a, gh, ga in datos:
                num[a] += w * gh
                den[a] += w * self.media * self.factor_local * self.ataque[h]
                num[h] += w * ga
                den[h] += w * self.media * self.factor_visit * self.ataque[a]
            for t in num:
                self.defensa[t] = (num[t] + previo) / (den[t] + previo)

    def lambdas(self, local_id: int, visitante_id: int) -> tuple[float, float]:
        return (
            self.media * self.factor_local * self.ataque[local_id] * self.defensa[visitante_id],
            self.media * self.factor_visit * self.ataque[visitante_id] * self.defensa[local_id],
        )

    def n(self, equipo_id: int) -> int:
        return self.conteo.get(equipo_id, 0)

    def ultimos(self, equipo_id: int, cantidad: int = 10) -> list[tuple[int, int]]:
        return self.historial.get(equipo_id, [])[-cantidad:]
