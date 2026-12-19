"""Mercados: nombres en español, cómo se resuelven y cómo se leen de las APIs."""

FINALES = {"FT", "AET", "PEN"}
ANULADOS = {"CANC", "ABD", "AWD", "WO"}
APLAZADOS = {"PST", "SUSP", "INT", "TBD"}

NOMBRE_MERCADO = {"1X2": "Resultado", "DNB": "Empate no apuesta", "GOLES": "Goles", "AMBOS": "Ambos marcan"}


def descripcion(mercado: str, seleccion: str, linea: float, local: str, visitante: str) -> str:
    if mercado == "1X2":
        return {"local": f"Gana {local}", "empate": "Empate", "visitante": f"Gana {visitante}"}[seleccion]
    if mercado == "DNB":
        return f"Empate no apuesta: {local if seleccion == 'local' else visitante}"
    if mercado == "GOLES":
        return f"{'Más' if seleccion == 'mas' else 'Menos'} de {linea:g} goles"
    if mercado == "AMBOS":
        return "Ambos marcan: sí" if seleccion == "si" else "Ambos marcan: no"
    return f"{mercado} {seleccion}"


def resultado(mercado: str, seleccion: str, linea: float, gl: int, gv: int) -> str:
    """'gana', 'pierde' o 'devuelve' según el marcador a los 90 minutos."""
    if mercado == "1X2":
        real = "local" if gl > gv else ("visitante" if gl < gv else "empate")
        return "gana" if real == seleccion else "pierde"
    if mercado == "DNB":
        if gl == gv:
            return "devuelve"
        gana_local = gl > gv
        return "gana" if gana_local == (seleccion == "local") else "pierde"
    if mercado == "GOLES":
        total = gl + gv
        if total == linea:
            return "devuelve"
        cumple = total > linea if seleccion == "mas" else total < linea
        return "gana" if cumple else "pierde"
    if mercado == "AMBOS":
        ambos = gl > 0 and gv > 0
        return "gana" if ambos == (seleccion == "si") else "pierde"
    raise ValueError(f"mercado desconocido: {mercado}")


def desde_api_football(apuesta: str, valor: str):
    """Convierte una cuota de API-Football en la clave (mercado, seleccion, linea)."""
    if apuesta == "Match Winner":
        return {"Home": ("1X2", "local", 0.0), "Draw": ("1X2", "empate", 0.0), "Away": ("1X2", "visitante", 0.0)}.get(valor)
    if apuesta == "Home/Away":
        return {"Home": ("DNB", "local", 0.0), "Away": ("DNB", "visitante", 0.0)}.get(valor)
    if apuesta == "Both Teams Score":
        return {"Yes": ("AMBOS", "si", 0.0), "No": ("AMBOS", "no", 0.0)}.get(valor)
    if apuesta == "Goals Over/Under":
        partes = valor.split()
        if len(partes) == 2 and partes[0] in ("Over", "Under"):
            try:
                linea = float(partes[1])
            except ValueError:
                return None
            if linea in (1.5, 2.5, 3.5):
                return ("GOLES", "mas" if partes[0] == "Over" else "menos", linea)
    return None
