"""Puntuación de 1 a 100 = probabilidad + ventaja + confianza."""

CONFIANZA_LIGA = {"verde": 1.0, "amarilla": 0.7, "roja": 0.4}


def _escala(valor: float, cero: float, uno: float) -> float:
    return max(0.0, min(1.0, (valor - cero) / (uno - cero)))


def puntuar(prob: float, ventaja: float, confianza_liga: str, partidos_min: int, alineacion: bool, cfg: dict) -> float:
    f_prob = _escala(prob, cfg["prob_cero"], cfg["prob_uno"])
    f_ventaja = _escala(min(ventaja, cfg["ventaja_tope"]), cfg["ventaja_cero"], cfg["ventaja_uno"])
    f_datos = max(0.0, min(1.0, partidos_min / cfg["partidos_confianza_total"]))
    f_confianza = 0.5 * CONFIANZA_LIGA.get(confianza_liga, 0.7) + 0.3 * f_datos + 0.2 * (1.0 if alineacion else 0.5)
    total = cfg["peso_prob"] * f_prob + cfg["peso_ventaja"] * f_ventaja + cfg["peso_confianza"] * f_confianza
    return round(100 * total, 1)
