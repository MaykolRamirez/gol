"""Probabilidades de cada mercado a partir de los goles esperados (distribución de Poisson)."""
import math

LINEAS_GOLES = (1.5, 2.5, 3.5)


def pmf(k: int, lam: float) -> float:
    return math.exp(-lam) * lam**k / math.factorial(k)


def matriz(lambda_local: float, lambda_visitante: float, max_goles: int = 10) -> list[list[float]]:
    """matriz[i][j] = probabilidad de que el partido termine i-j."""
    pl = [pmf(i, lambda_local) for i in range(max_goles + 1)]
    pv = [pmf(j, lambda_visitante) for j in range(max_goles + 1)]
    m = [[pl[i] * pv[j] for j in range(max_goles + 1)] for i in range(max_goles + 1)]
    total = sum(sum(f) for f in m)
    return [[x / total for x in f] for f in m]


def probabilidades(lambda_local: float, lambda_visitante: float) -> dict:
    """Devuelve {(mercado, seleccion, linea): (prob_gana, prob_devuelve)}."""
    m = matriz(lambda_local, lambda_visitante)
    n = len(m)
    p_local = sum(m[i][j] for i in range(n) for j in range(n) if i > j)
    p_empate = sum(m[i][i] for i in range(n))
    p_visit = sum(m[i][j] for i in range(n) for j in range(n) if i < j)
    p_ambos = sum(m[i][j] for i in range(1, n) for j in range(1, n))

    salida = {
        ("1X2", "local", 0.0): (p_local, 0.0),
        ("1X2", "empate", 0.0): (p_empate, 0.0),
        ("1X2", "visitante", 0.0): (p_visit, 0.0),
        # Empate no apuesta: si hay empate se devuelve el dinero.
        ("DNB", "local", 0.0): (p_local, p_empate),
        ("DNB", "visitante", 0.0): (p_visit, p_empate),
        ("AMBOS", "si", 0.0): (p_ambos, 0.0),
        ("AMBOS", "no", 0.0): (1 - p_ambos, 0.0),
    }
    for linea in LINEAS_GOLES:
        p_mas = sum(m[i][j] for i in range(n) for j in range(n) if i + j > linea)
        salida[("GOLES", "mas", linea)] = (p_mas, 0.0)
        salida[("GOLES", "menos", linea)] = (1 - p_mas, 0.0)
    return salida


def prob_condicional(p_gana: float, p_devuelve: float) -> float:
    """Probabilidad de ganar sin contar los casos en que se devuelve el dinero."""
    return p_gana / (1 - p_devuelve) if p_devuelve < 1 else 0.0
