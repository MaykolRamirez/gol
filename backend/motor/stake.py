"""Cuánto apostar: criterio de Kelly fraccionado con topes."""


def kelly(p_gana: float, p_devuelve: float, cuota: float) -> float:
    b = cuota - 1
    if b <= 0:
        return 0.0
    p_pierde = max(0.0, 1 - p_gana - p_devuelve)
    return max(0.0, (p_gana * b - p_pierde) / b)


def stake(p_gana: float, p_devuelve: float, cuota: float, capital: float, cfg: dict,
          tipo: str = "simple", reduccion: float = 1.0) -> float:
    fraccion = kelly(p_gana, p_devuelve, cuota) * cfg["fraccion_kelly"]
    tope = cfg["max_simple"] if tipo == "simple" else cfg["max_doble"]
    fraccion = min(fraccion, tope) * reduccion
    return max(0.0, round(capital * fraccion, 2))


def combinar(piernas: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    """Une varias selecciones (p_gana, p_devuelve, cuota) en una combinada.

    Es una estimación prudente: si una pierna se devuelve, se cuenta como devolución.
    """
    p_todas = 1.0
    p_ninguna_pierde = 1.0
    cuota = 1.0
    for p_gana, p_devuelve, c in piernas:
        p_todas *= p_gana
        p_ninguna_pierde *= p_gana + p_devuelve
        cuota *= c
    return p_todas, max(0.0, p_ninguna_pierde - p_todas), cuota
