"""El modelo de copas debe usar los partidos de liga y calibrar ligas con los cruces."""
from datetime import datetime, timedelta, timezone

from backend.motor.fuerzas import ModeloConjunto

REF = datetime(2026, 11, 24, tzinfo=timezone.utc)


def _p(dias, local, visit, gl, gv):
    return {"fecha_utc": (REF - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "local_id": local, "visitante_id": visit, "goles_local": gl, "goles_visitante": gv}


def _liga(equipos, goles_fuerte, inicio):
    """Liga donde el primer equipo domina a los demás."""
    partidos, d = [], inicio
    for _ in range(3):
        for i, a in enumerate(equipos):
            for b in equipos[i + 1:]:
                gl, gv = (goles_fuerte, 0) if a == equipos[0] else (1, 1)
                partidos.append(_p(d, a, b, gl, gv))
                d += 1
    return partidos


def test_suma_partidos_de_liga():
    partidos = _liga([1, 2, 3, 4], 3, 1) + [_p(0.5, 1, 10, 1, 1)]
    m = ModeloConjunto(partidos, REF)
    assert m.n(1) >= 8  # en la copa solo tiene 1 partido, pero cuenta los de liga
    assert m.n(10) == 1


def test_la_misma_competicion_pesa_mas():
    # El equipo 1 golea en liga (competición 100) pero en la copa (200) empata siempre 0-0.
    liga = [dict(p, competicion_id=100) for p in _liga([1, 2, 3, 4], 4, 5)]
    copa = [dict(_p(1 + i * 0.1, 1, 20 + i, 0, 0), competicion_id=200) for i in range(4)]
    copa += [dict(_p(1.5 + i * 0.1, 20 + i, 21 + i, 1, 1), competicion_id=200) for i in range(3)]
    igual = ModeloConjunto(liga + copa, REF, competicion_id=200, peso_otras=1.0)
    copa_pesa_mas = ModeloConjunto(liga + copa, REF, competicion_id=200, peso_otras=0.3)
    assert copa_pesa_mas.lambdas(1, 22)[0] < igual.lambdas(1, 22)[0]


def test_cruces_calibran_ligas():
    # Liga A (1-4) y liga B (11-14): los líderes dominan igual en su liga,
    # pero en los cruces los equipos de A le ganan siempre a los de B.
    partidos = _liga([1, 2, 3, 4], 3, 1) + _liga([11, 12, 13, 14], 3, 1)
    for i, (a, b) in enumerate([(2, 12), (12, 3), (4, 13), (13, 2), (3, 14), (14, 4)]):
        partidos.append(_p(0.5 + i * 0.1, a, b, 3, 0) if a < 10 else _p(0.5 + i * 0.1, a, b, 0, 3))
    m = ModeloConjunto(partidos, REF)
    lam_a, lam_b = m.lambdas(1, 11)
    assert lam_a > lam_b  # el líder de la liga fuerte es favorito ante el líder de la débil
