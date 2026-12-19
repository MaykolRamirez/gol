"""Modelo de conteo por equipo para estadísticas del partido (córners, faltas, tarjetas, tiros).

La misma idea que la fuerza de ataque y defensa de los goles, aplicada a cualquier cosa que se
cuente: cuántos córners genera un equipo cuando juega de local y cuántos concede el rival
cuando juega de visitante. Lo reciente pesa más (vida media) y se suaviza hacia la media de la
liga para que pocos partidos no engañen.

    esperado_local     = media_local     × genera_local(local)     × concede_visitante(visitante)
    esperado_visitante = media_visitante × genera_visitante(visit.) × concede_local(local)

Estas estadísticas varían más que una Poisson (un partido abierto tiene muchos córners de los
dos lados), así que se usa una binomial negativa cuya dispersión se estima con los datos de la
liga. Da rangos más realistas que una Poisson.
"""
import math
from collections import defaultdict
from datetime import datetime

from .. import reloj

DISPERSION_POISSON = 1e4  # r por encima de esto ≈ Poisson


def pmf_nb(k: int, media: float, r: float) -> float:
    """Binomial negativa con media `media` y dispersión r (Var = media + media²/r)."""
    if media <= 0:
        return 1.0 if k == 0 else 0.0
    if r >= DISPERSION_POISSON:
        return math.exp(k * math.log(media) - media - math.lgamma(k + 1))
    p = r / (r + media)
    return math.exp(math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1) + r * math.log(p) + k * math.log(1 - p))


def distribucion(media: float, r: float) -> list[float]:
    kmax = int(media * 4 + 20)
    d = [pmf_nb(k, media, r) for k in range(kmax + 1)]
    total = sum(d)
    return [x / total for x in d]


def distribucion_total(media_l: float, media_v: float, r: float) -> list[float]:
    """Probabilidad de cada total (local + visitante), suponiendo que son independientes."""
    dl, dv = distribucion(media_l, r), distribucion(media_v, r)
    total = [0.0] * (len(dl) + len(dv) - 1)
    for i, a in enumerate(dl):
        if a < 1e-12:
            continue
        for j, b in enumerate(dv):
            total[i + j] += a * b
    return total


def prob_mas(distribucion_total_: list[float], linea: float) -> float:
    return sum(p for k, p in enumerate(distribucion_total_) if k > linea)


class ModeloConteo:
    """partidos: [{"local_id", "visitante_id", "fecha_utc", "x": cantidad del local, "y": del visitante}]."""

    def __init__(self, partidos: list[dict], referencia: datetime, vida_media_dias: float = 90, suavizado: float = 4):
        self.k = suavizado
        self.agg = defaultdict(lambda: {"wh": 0.0, "fh": 0.0, "ch": 0.0, "wa": 0.0, "fa": 0.0, "ca": 0.0, "n": 0})
        self.historial = defaultdict(list)  # totales de cada partido del equipo (los dos equipos)
        datos = []
        suma_w = suma_l = suma_v = 0.0
        for p in sorted(partidos, key=lambda x: x["fecha_utc"]):
            dias = (referencia - reloj.leer(p["fecha_utc"])).total_seconds() / 86400
            if dias < 0 or p["x"] is None or p["y"] is None:
                continue
            w = 0.5 ** (dias / vida_media_dias)
            x, y = p["x"], p["y"]
            datos.append((w, p["local_id"], p["visitante_id"], x, y))
            suma_w += w
            suma_l += w * x
            suma_v += w * y
            loc, vis = self.agg[p["local_id"]], self.agg[p["visitante_id"]]
            loc["wh"] += w
            loc["fh"] += w * x
            loc["ch"] += w * y
            loc["n"] += 1
            vis["wa"] += w
            vis["fa"] += w * y
            vis["ca"] += w * x
            vis["n"] += 1
            self.historial[p["local_id"]].append(x + y)
            self.historial[p["visitante_id"]].append(x + y)
        self.n_partidos = len(datos)
        self.media_local = max(0.1, suma_l / suma_w) if suma_w else 1.0
        self.media_visitante = max(0.1, suma_v / suma_w) if suma_w else 1.0
        self.r = self._dispersion(datos)

    def _ratio(self, cantidad: float, peso: float, media: float) -> float:
        return ((cantidad + self.k * media) / (peso + self.k)) / media

    def esperados(self, local_id: int, visitante_id: int) -> tuple[float, float]:
        loc, vis = self.agg[local_id], self.agg[visitante_id]
        return (
            self.media_local * self._ratio(loc["fh"], loc["wh"], self.media_local) * self._ratio(vis["ca"], vis["wa"], self.media_local),
            self.media_visitante * self._ratio(vis["fa"], vis["wa"], self.media_visitante)
            * self._ratio(loc["ch"], loc["wh"], self.media_visitante),
        )

    def _dispersion(self, datos) -> float:
        """Método de momentos: E[(x − m)² − m] = m²/r, con las medias que da el propio modelo."""
        if len(datos) < 20:
            return DISPERSION_POISSON
        num = den = 0.0
        for w, h, a, x, y in datos:
            ml, mv = self.esperados(h, a)
            num += w * ((x - ml) ** 2 - ml + (y - mv) ** 2 - mv)
            den += w * (ml**2 + mv**2)
        inversa = num / den if den else 0.0
        return 1.0 / inversa if inversa > 1.0 / DISPERSION_POISSON else DISPERSION_POISSON

    def probabilidades(self, local_id: int, visitante_id: int, lineas) -> tuple[dict, float]:
        """({("mas"|"menos", linea): probabilidad}, total esperado)."""
        ml, mv = self.esperados(local_id, visitante_id)
        d = distribucion_total(ml, mv, self.r)
        salida = {}
        for linea in lineas:
            p = prob_mas(d, linea)
            salida[("mas", float(linea))] = p
            salida[("menos", float(linea))] = 1 - p
        return salida, ml + mv

    def n(self, equipo_id: int) -> int:
        return self.agg[equipo_id]["n"] if equipo_id in self.agg else 0

    def ultimos(self, equipo_id: int, cantidad: int = 10) -> list[float]:
        """Totales de los últimos partidos del equipo."""
        return self.historial.get(equipo_id, [])[-cantidad:]
