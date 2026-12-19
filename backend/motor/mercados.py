"""Mercados: nombres en español y cómo se resuelven con el resultado real."""

FINALES = {"FT", "AET", "PEN"}
ANULADOS = {"CANC", "ABD", "AWD", "WO"}
APLAZADOS = {"PST", "SUSP", "INT", "TBD"}

NOMBRE_MERCADO = {
    "1X2": "Resultado", "DC": "Doble oportunidad", "GOLES": "Goles", "AMBOS": "Ambos marcan",
    "CORNERS": "Córners", "FALTAS": "Faltas", "TARJETAS": "Tarjetas amarillas",
    "TIROS": "Tiros", "TIROS_PUERTA": "Tiros a puerta",
    "DNB": "Empate no apuesta",  # solo en el archivo de la Temporada 1
}
# Mercados de estadísticas: (unidad, columna del local, columna del visitante) en la tabla estadisticas
ESTADISTICAS = {
    "CORNERS": ("córners", "corners_l", "corners_v"),
    "FALTAS": ("faltas", "faltas_l", "faltas_v"),
    "TARJETAS": ("tarjetas amarillas", "amarillas_l", "amarillas_v"),
    "TIROS": ("tiros", "tiros_l", "tiros_v"),
    "TIROS_PUERTA": ("tiros a puerta", "tiros_puerta_l", "tiros_puerta_v"),
}
GRUPO = {"1X2": "resultado", "DC": "resultado", "GOLES": "goles", "AMBOS": "goles",
         "CORNERS": "estadisticas", "TIROS": "estadisticas", "TIROS_PUERTA": "estadisticas",
         "FALTAS": "disciplina", "TARJETAS": "disciplina"}


def descripcion(mercado: str, seleccion: str, linea: float, local: str, visitante: str) -> str:
    if mercado == "1X2":
        return {"local": f"Gana {local}", "empate": "Empate", "visitante": f"Gana {visitante}"}[seleccion]
    if mercado == "DC":
        return {"1X": f"{local} o empate", "X2": f"{visitante} o empate", "12": "Gana alguno (no hay empate)"}[seleccion]
    if mercado == "DNB":
        return f"Empate no apuesta: {local if seleccion == 'local' else visitante}"
    if mercado == "GOLES":
        return f"{'Más' if seleccion == 'mas' else 'Menos'} de {linea:g} goles"
    if mercado == "AMBOS":
        return "Ambos marcan: sí" if seleccion == "si" else "Ambos marcan: no"
    if mercado in ESTADISTICAS:
        return f"{'Más' if seleccion == 'mas' else 'Menos'} de {linea:g} {ESTADISTICAS[mercado][0]}"
    return f"{mercado} {seleccion}"


def _mas_menos(seleccion: str, total: float, linea: float) -> str:
    if total == linea:
        return "devuelve"  # no pasa con líneas .5, pero por si acaso
    cumple = total > linea if seleccion == "mas" else total < linea
    return "gana" if cumple else "pierde"


def resultado(mercado: str, seleccion: str, linea: float, gl: int, gv: int, stats: dict | None = None) -> str | None:
    """'gana', 'pierde' o 'devuelve' según el resultado a los 90 minutos.

    Los mercados de estadísticas necesitan la fila de la tabla estadisticas: sin ella devuelve None
    (todavía no se sabe)."""
    if mercado == "1X2":
        real = "local" if gl > gv else ("visitante" if gl < gv else "empate")
        return "gana" if real == seleccion else "pierde"
    if mercado == "DC":
        real = "1" if gl > gv else ("2" if gl < gv else "X")
        return "gana" if real in seleccion else "pierde"
    if mercado == "DNB":
        if gl == gv:
            return "devuelve"
        return "gana" if (gl > gv) == (seleccion == "local") else "pierde"
    if mercado == "GOLES":
        return _mas_menos(seleccion, gl + gv, linea)
    if mercado == "AMBOS":
        ambos = gl > 0 and gv > 0
        return "gana" if ambos == (seleccion == "si") else "pierde"
    if mercado in ESTADISTICAS:
        _, col_l, col_v = ESTADISTICAS[mercado]
        if not stats or stats.get(col_l) is None or stats.get(col_v) is None:
            return None
        return _mas_menos(seleccion, stats[col_l] + stats[col_v], linea)
    raise ValueError(f"mercado desconocido: {mercado}")
