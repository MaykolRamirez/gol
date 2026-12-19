"""El embudo de filtros: decide qué pronósticos de un partido pasan. Sin cuotas.

Capa 1: el partido (liga, datos suficientes de los dos equipos).
Capa 2: el modelo (probabilidad mínima, no casi segura, y lift: que sepa más que la liga).
Capa 3: los últimos partidos de cada equipo confirman el pronóstico.
Capa 4: puntuación mínima (probabilidad, lift y confianza en la liga y los datos).
Capa 5: como mucho max_por_partido pronósticos principales por partido, de mercados distintos.

Todo pronóstico con probabilidad >= guardar_desde se devuelve (pase o no) con su lift, su
puntuación y si pasó la capa 3: así se pueden evaluar después las variantes en sombra.
"""
from .mercados import ESTADISTICAS, NOMBRE_MERCADO
from .modelo_poisson import probabilidades
from .puntuacion import puntuar


def _tasa(historial, condicion) -> float:
    if not historial:
        return 0.0
    return sum(1 for x in historial if condicion(x)) / len(historial)


def _frecuencia(hist_local, hist_visit, condicion) -> float:
    """Se exige que se cumpla en los dos equipos: se toma la menor de las dos tasas."""
    return min(_tasa(hist_local, condicion), _tasa(hist_visit, condicion))


def capa3_goles(clave, lam_l, lam_v, hist_l, hist_v, cfg) -> tuple[bool, str]:
    """hist_*: últimos partidos de cada equipo como (goles a favor, goles en contra)."""
    mercado, seleccion, linea = clave
    if mercado == "GOLES":
        total = lam_l + lam_v
        if seleccion == "mas":
            necesario = linea + cfg["margen_lambda_mas"]
            if total < necesario:
                return False, f"goles esperados {total:.2f}, se necesitan {necesario:.2f} o más"
            frec = _frecuencia(hist_l, hist_v, lambda r: r[0] + r[1] > linea)
        else:
            necesario = linea - cfg["margen_lambda_menos"]
            if total > necesario:
                return False, f"goles esperados {total:.2f}, se necesitan {necesario:.2f} o menos"
            frec = _frecuencia(hist_l, hist_v, lambda r: r[0] + r[1] < linea)
        if frec < cfg["frecuencia_min"]:
            return False, f"solo el {frec:.0%} de los últimos partidos lo cumple (mínimo {cfg['frecuencia_min']:.0%})"
        return True, f"goles esperados {total:.2f}; se cumplió en el {frec:.0%} de los últimos partidos"

    if mercado == "AMBOS":
        if seleccion == "si":
            marca = min(_tasa(hist_l, lambda r: r[0] > 0), _tasa(hist_v, lambda r: r[0] > 0))
            concede = min(_tasa(hist_l, lambda r: r[1] > 0), _tasa(hist_v, lambda r: r[1] > 0))
            if marca < cfg["ambos_tasa_marca"] or concede < cfg["ambos_tasa_concede"]:
                return False, f"marcan en el {marca:.0%} y conceden en el {concede:.0%} de sus partidos"
            return True, f"ambos marcan en el {marca:.0%} y conceden en el {concede:.0%} de sus partidos"
        frec = _frecuencia(hist_l, hist_v, lambda r: r[0] == 0 or r[1] == 0)
        if frec < cfg["frecuencia_min"]:
            return False, f"solo el {frec:.0%} de los últimos partidos terminó sin que marquen ambos"
        return True, f"el {frec:.0%} de los últimos partidos terminó sin que marquen ambos"

    if mercado == "1X2":
        if seleccion == "empate":
            return False, "el empate no se recomienda: ningún modelo lo predice bien"
        diferencia = lam_l - lam_v if seleccion == "local" else lam_v - lam_l
        if diferencia < cfg["resultado_diferencia_lambda"]:
            return False, f"diferencia de goles esperados {diferencia:+.2f}, se necesita {cfg['resultado_diferencia_lambda']:+.2f}"
        return True, f"ventaja de {diferencia:.2f} goles esperados a favor"

    if mercado == "DC":
        if seleccion == "12":
            frec = _frecuencia(hist_l, hist_v, lambda r: r[0] != r[1])
            if frec < cfg["frecuencia_min"]:
                return False, f"solo el {frec:.0%} de sus últimos partidos tuvo ganador"
            return True, f"el {frec:.0%} de sus últimos partidos tuvo ganador"
        favorito_local = seleccion == "1X"
        diferencia = lam_l - lam_v if favorito_local else lam_v - lam_l
        minimo = cfg["doble_oportunidad_diferencia_lambda"]
        if diferencia < minimo:
            return False, f"diferencia de goles esperados {diferencia:+.2f}, se necesita {minimo:+.2f}"
        frec = _tasa(hist_l if favorito_local else hist_v, lambda r: r[0] >= r[1])
        if frec < cfg["frecuencia_min"]:
            return False, f"no perdió solo en el {frec:.0%} de sus últimos partidos"
        return True, f"no perdió en el {frec:.0%} de sus últimos partidos; {diferencia:+.2f} goles esperados"

    return False, "mercado no disponible"


def capa3_estadistica(mercado, seleccion, linea, esperado, hist_l, hist_v, cfg) -> tuple[bool, str]:
    """hist_*: totales (los dos equipos) de los últimos partidos de cada equipo."""
    unidad = ESTADISTICAS[mercado][0]
    if min(len(hist_l), len(hist_v)) < 5:
        return False, f"pocos partidos recientes con {unidad}"
    if seleccion == "mas":
        frec = _frecuencia(hist_l, hist_v, lambda t: t > linea)
    else:
        frec = _frecuencia(hist_l, hist_v, lambda t: t < linea)
    if frec < cfg["frecuencia_min"]:
        return False, f"solo el {frec:.0%} de sus últimos partidos lo cumple (mínimo {cfg['frecuencia_min']:.0%})"
    return True, f"se esperan {esperado:.1f} {unidad}; se cumplió en el {frec:.0%} de sus últimos partidos"


def _veredicto(v: str, capa: int, motivo: str) -> dict:
    return {"veredicto": v, "capa": capa, "motivo": motivo}


def evaluar_partido(partido: dict, comp: dict, modelo, modelos_conteo: dict, bases: dict, alineacion: bool, cfg: dict):
    """Devuelve (veredicto, pronósticos, esperados).

    modelo: goles (Modelo o ModeloConjunto). modelos_conteo: {mercado: ModeloConteo} de la liga.
    bases: {(mercado, seleccion, linea): frecuencia en la liga}."""
    c1, c2, c3, c4, c5 = cfg["capa1"], cfg["capa2"], cfg["capa3"], cfg["capa4"], cfg["capa5"]
    loc, vis = partido["local_id"], partido["visitante_id"]
    lam_l, lam_v = modelo.lambdas(loc, vis)
    esperados = {"GOLES": [round(lam_l, 3), round(lam_v, 3)]}
    n_min = min(modelo.n(loc), modelo.n(vis))

    # Capa 1: el partido
    if comp["tipo"] == "abierta" and comp["confianza"] == "roja" and c1["excluir_confianza_roja_abiertas"]:
        return _veredicto("no", 1, "liga en rojo según tu historial"), [], esperados
    if n_min < c1["min_partidos_equipo"]:
        return _veredicto("no", 1, f"pocos datos: un equipo tiene {n_min} partidos (mínimo {c1['min_partidos_equipo']})"), [], esperados

    activos = set(cfg["mercados_activos"])
    candidatos = []  # (clave, prob, esperado, ok3, texto3, n_min del mercado)
    hist_l = modelo.ultimos(loc, c3["partidos_recientes"])
    hist_v = modelo.ultimos(vis, c3["partidos_recientes"])
    for clave, prob in probabilidades(lam_l, lam_v, cfg["lineas"].get("GOLES", [])).items():
        if clave[0] in activos:
            ok3, texto3 = capa3_goles(clave, lam_l, lam_v, hist_l, hist_v, c3)
            candidatos.append((clave, prob, lam_l + lam_v, ok3, texto3, n_min))

    sin_datos = []
    for mercado, m in modelos_conteo.items():
        if mercado not in activos:
            continue
        n_stats = min(m.n(loc), m.n(vis))
        if n_stats < c1["min_partidos_estadisticas"]:
            sin_datos.append(NOMBRE_MERCADO[mercado].lower())
            continue
        esperados[mercado] = [round(x, 2) for x in m.esperados(loc, vis)]
        probs, total = m.probabilidades(loc, vis, cfg["lineas"].get(mercado, []))
        h_l, h_v = m.ultimos(loc, c3["partidos_recientes"]), m.ultimos(vis, c3["partidos_recientes"])
        for (seleccion, linea), prob in probs.items():
            ok3, texto3 = capa3_estadistica(mercado, seleccion, linea, total, h_l, h_v, c3)
            candidatos.append(((mercado, seleccion, linea), prob, total, ok3, texto3, min(n_min, n_stats)))

    pronosticos = []
    # El modelo exagera (en el backtest decía 81 % y acertaba 77 %): su probabilidad se acerca a la de
    # la liga en esta proporción (1.0 = sin corregir). En goles y ambos marcan exagera más.
    confianza = cfg["modelo"].get("confianza_modelo", 1.0)
    por_mercado = cfg["modelo"].get("confianza_por_mercado", {})
    for clave, prob, esperado, ok3, texto3, n_datos in candidatos:
        mercado, seleccion, linea = clave
        base = bases.get(clave)
        if base is not None:
            prob = base + por_mercado.get(mercado, confianza) * (prob - base)
        if prob < cfg["guardar_desde"]:
            continue
        lift = prob - base if base is not None else None
        p = {
            "mercado": mercado, "seleccion": seleccion, "linea": float(linea), "prob": round(prob, 4),
            "base": round(base, 4) if base is not None else None, "lift": round(lift, 4) if lift is not None else None,
            "esperado": round(esperado, 2), "ok3": 1 if ok3 else 0, "principal": 0,
            "puntuacion": puntuar(prob, lift or 0.0, comp["confianza"], n_datos, alineacion, cfg["puntuacion"]),
            "estado": "no", "capa": 2, "motivo": "",
        }
        pronosticos.append(p)
        frente_liga = f"la liga: {base:.0%}" if base is not None else "sin frecuencia de la liga"
        if prob < c2["prob_min"]:
            p["motivo"] = f"probabilidad {prob:.0%}, mínimo {c2['prob_min']:.0%}"
        elif prob > c2["prob_max"]:
            p["motivo"] = f"probabilidad {prob:.0%}: casi seguro, aporta poco (máximo {c2['prob_max']:.0%})"
        elif lift is None:
            p["motivo"] = "todavía no hay frecuencia de la liga para compararlo"
        elif lift < c2["lift_min"]:
            p["motivo"] = f"solo {lift * 100:+.0f} puntos sobre la liga ({base:.0%}), mínimo +{c2['lift_min'] * 100:.0f}"
        elif not ok3:
            p["capa"], p["motivo"] = 3, texto3
        elif p["puntuacion"] < c4["puntuacion_min"]:
            p["capa"], p["motivo"] = 4, f"puntuación {p['puntuacion']:.0f}, mínimo {c4['puntuacion_min']}"
        else:
            p["estado"], p["capa"] = "pasa", 5
            p["motivo"] = f"{texto3}; {frente_liga}; " + ("alineación confirmada" if alineacion else "alineación pendiente")

    # "Casi pasa": se quedó cerca de la probabilidad o del lift mínimos.
    for p in pronosticos:
        if (p["estado"] == "no" and c2["prob_min"] - cfg["casi_margen"] <= p["prob"] <= c2["prob_max"]
                and p["lift"] is not None and p["lift"] >= c2["lift_min"] - 0.02):
            p["estado"] = "casi"

    # Capa 5: los mejores por puntuación, de mercados distintos, son los principales del partido.
    pasan = sorted((p for p in pronosticos if p["estado"] == "pasa"), key=lambda p: (p["puntuacion"], p["prob"]), reverse=True)
    elegidos = set()
    for p in pasan:
        if len(elegidos) < c5["max_por_partido"] and p["mercado"] not in elegidos:
            p["principal"] = 1
            elegidos.add(p["mercado"])

    if pasan:
        return _veredicto("pasa", 5, f"{len(pasan)} pronósticos pasan todos los filtros"), pronosticos, esperados
    nota = f" (sin datos suficientes de {', '.join(sin_datos)})" if sin_datos else ""
    casi = [p for p in pronosticos if p["estado"] == "casi"]
    if casi:
        mejor = max(casi, key=lambda p: (p["capa"], p["puntuacion"]))
        return _veredicto("casi", mejor["capa"], mejor["motivo"] + nota), pronosticos, esperados
    if pronosticos:
        mejor = max(pronosticos, key=lambda p: (p["capa"], p["puntuacion"]))
        return _veredicto("no", mejor["capa"], mejor["motivo"] + nota), pronosticos, esperados
    return _veredicto("no", 2, "ningún pronóstico llega a la probabilidad mínima" + nota), pronosticos, esperados
