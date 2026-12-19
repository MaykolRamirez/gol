"""Probabilidades de los mercados de goles a partir de los goles esperados (distribución de Poisson)."""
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


def probabilidades(lambda_local: float, lambda_visitante: float, lineas=LINEAS_GOLES) -> dict:
    """Devuelve {(mercado, seleccion, linea): probabilidad}."""
    m = matriz(lambda_local, lambda_visitante)
    n = len(m)
    p_local = sum(m[i][j] for i in range(n) for j in range(n) if i > j)
    p_empate = sum(m[i][i] for i in range(n))
    p_visit = sum(m[i][j] for i in range(n) for j in range(n) if i < j)
    p_ambos = sum(m[i][j] for i in range(1, n) for j in range(1, n))

    salida = {
        ("1X2", "local", 0.0): p_local,
        ("1X2", "empate", 0.0): p_empate,
        ("1X2", "visitante", 0.0): p_visit,
        ("DC", "1X", 0.0): p_local + p_empate,
        ("DC", "X2", 0.0): p_visit + p_empate,
        ("DC", "12", 0.0): p_local + p_visit,
        ("AMBOS", "si", 0.0): p_ambos,
        ("AMBOS", "no", 0.0): 1 - p_ambos,
    }
    for linea in lineas:
        p_mas = sum(m[i][j] for i in range(n) for j in range(n) if i + j > linea)
        salida[("GOLES", "mas", float(linea))] = p_mas
        salida[("GOLES", "menos", float(linea))] = 1 - p_mas
    return salida
