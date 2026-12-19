"""El embudo de filtros: decide qué selecciones de un partido pasan.

Capa 1: el partido (liga, datos suficientes, partido trampa).
Capa 2: el modelo (probabilidad, cuota, ventaja, acuerdo con el mercado, estabilidad).
Capa 3: datos propios de cada mercado (goles esperados, frecuencias).
Capa 4: puntuación mínima (incluye si la alineación está confirmada).
Capa 5: una sola selección por partido.
"""
from collections import defaultdict

from .modelo_poisson import prob_condicional, probabilidades
from .puntuacion import puntuar

SELECCIONES_POR_GRUPO = {"1X2": 3, "DNB": 2, "GOLES": 2, "AMBOS": 2}


def _tasa(historial, condicion) -> float:
    if not historial:
        return 0.0
    return sum(1 for gf, gc in historial if condicion(gf, gc)) / len(historial)


def _frecuencia(hist_local, hist_visit, condicion) -> float:
    """Se exige que se cumpla en los dos equipos: se toma la menor de las dos tasas."""
    return min(_tasa(hist_local, condicion), _tasa(hist_visit, condicion))


def capa3(clave, lambda_local, lambda_visit, hist_local, hist_visit, cfg) -> tuple[bool, str]:
    mercado, seleccion, linea = clave
    if mercado == "GOLES":
        total = lambda_local + lambda_visit
        if seleccion == "mas":
            necesario = linea + cfg["margen_lambda_mas"]
            if total < necesario:
                return False, f"goles esperados {total:.2f}, se necesitan {necesario:.2f} o más"
            frec = _frecuencia(hist_local, hist_visit, lambda gf, gc: gf + gc > linea)
        else:
            necesario = linea - cfg["margen_lambda_menos"]
            if total > necesario:
                return False, f"goles esperados {total:.2f}, se necesitan {necesario:.2f} o menos"
            frec = _frecuencia(hist_local, hist_visit, lambda gf, gc: gf + gc < linea)
        if frec < cfg["frecuencia_min"]:
            return False, f"solo el {frec:.0%} de los últimos partidos lo cumple (mínimo {cfg['frecuencia_min']:.0%})"
        return True, f"goles esperados {total:.2f}; se cumplió en el {frec:.0%} de los últimos partidos"

    if mercado == "AMBOS":
        if seleccion == "si":
            marca = min(_tasa(hist_local, lambda gf, gc: gf > 0), _tasa(hist_visit, lambda gf, gc: gf > 0))
            concede = min(_tasa(hist_local, lambda gf, gc: gc > 0), _tasa(hist_visit, lambda gf, gc: gc > 0))
            if marca < cfg["ambos_tasa_marca"] or concede < cfg["ambos_tasa_concede"]:
                return False, f"marcan en el {marca:.0%} y conceden en el {concede:.0%} de sus partidos"
            return True, f"ambos marcan en el {marca:.0%} y conceden en el {concede:.0%} de sus partidos"
        frec = _frecuencia(hist_local, hist_visit, lambda gf, gc: gf == 0 or gc == 0)
        if frec < cfg["frecuencia_min"]:
            return False, f"solo el {frec:.0%} de los últimos partidos terminó sin que marquen ambos"
        return True, f"el {frec:.0%} de los últimos partidos terminó sin que marquen ambos"

    if mercado in ("1X2", "DNB"):
        if seleccion == "empate":
            return False, "el empate no se recomienda en la versión 1"
        diferencia = lambda_local - lambda_visit if seleccion == "local" else lambda_visit - lambda_local
        if diferencia < cfg["resultado_diferencia_lambda"]:
            return False, f"diferencia de goles esperados {diferencia:+.2f}, se necesita {cfg['resultado_diferencia_lambda']:+.2f}"
        return True, f"ventaja de {diferencia:.2f} goles esperados a favor"

    return False, "mercado no disponible"


def prob_mercado(cuotas: dict) -> dict:
    """Probabilidad que da el mercado (sin el margen de la casa), con el promedio de casas."""
    grupos = defaultdict(dict)
    for clave, lista in cuotas.items():
        valores = [q for _, q, fuente in lista if fuente != "manual"]
        if valores:
            mercado, _, linea = clave
            grupos[(mercado, linea)][clave] = sum(valores) / len(valores)
    salida = {}
    for (mercado, _), d in grupos.items():
        if len(d) < SELECCIONES_POR_GRUPO.get(mercado, 2):
            continue
        implicitas = {k: 1 / v for k, v in d.items()}
        total = sum(implicitas.values())
        salida.update({k: v / total for k, v in implicitas.items()})
    return salida


def detectar_trampa(cuotas: dict, apertura: dict, limite: float) -> str | None:
    actuales = {}
    for lado in ("local", "visitante"):
        valores = [q for _, q, fuente in cuotas.get(("1X2", lado, 0.0), []) if fuente != "manual"]
        if valores:
            actuales[lado] = sum(valores) / len(valores)
    if len(actuales) < 2:
        return None
    favorito = min(actuales, key=actuales.get)
    inicial = apertura.get(("1X2", favorito, 0.0))
    if not inicial:
        return None
    caida = 1 - actuales[favorito] / inicial
    if caida > limite:
        return (f"la cuota del favorito bajó un {caida:.0%} desde la apertura ({inicial:.2f} → "
                f"{actuales[favorito]:.2f}): posible partido trampa, revisa noticias")
    return None


def _veredicto(v: str, capa: int, motivo: str) -> dict:
    return {"veredicto": v, "capa": capa, "motivo": motivo}


def evaluar_partido(partido: dict, comp: dict, modelo, cuotas: dict, apertura: dict, alineacion: bool, cfg: dict):
    """Devuelve (veredicto, selecciones, (lambda_local, lambda_visitante))."""
    c1, c2, cc, c3, c4 = cfg["capa1"], cfg["capa2"], cfg["combinables"], cfg["capa3"], cfg["capa4"]
    lam_l, lam_v = modelo.lambdas(partido["local_id"], partido["visitante_id"])
    lambdas = (round(lam_l, 3), round(lam_v, 3))
    n_min = min(modelo.n(partido["local_id"]), modelo.n(partido["visitante_id"]))

    # Capa 1: el partido
    if comp["tipo"] == "abierta" and comp["confianza"] == "roja" and c1["excluir_confianza_roja_abiertas"]:
        return _veredicto("no", 1, "liga en rojo según tu historial"), [], lambdas
    if n_min < c1["min_partidos_equipo"]:
        return _veredicto("no", 1, f"pocos datos: un equipo tiene {n_min} partidos (mínimo {c1['min_partidos_equipo']})"), [], lambdas
    trampa = detectar_trampa(cuotas, apertura, c1["caida_cuota_trampa"])
    if trampa:
        return _veredicto("no", 1, trampa), [], lambdas

    hist_l = modelo.ultimos(partido["local_id"], c3["partidos_recientes"])
    hist_v = modelo.ultimos(partido["visitante_id"], c3["partidos_recientes"])
    mercado_justo = prob_mercado(cuotas)

    # Capa 2 a nivel de partido: si el modelo y el mercado no coinciden en quién es favorito,
    # al modelo le falta información de este partido y ningún mercado suyo es fiable.
    # Las selecciones se calculan igual y se guardan como "descartada" para poder comprobar
    # después si el filtro acertó (¿tenía razón el modelo o el mercado?).
    probs_modelo = probabilidades(lam_l, lam_v)
    discrepancia = None
    for lado in ("local", "visitante"):
        pm_lado = mercado_justo.get(("1X2", lado, 0.0))
        if pm_lado is None:
            continue
        p_lado = probs_modelo[("1X2", lado, 0.0)][0]
        if abs(p_lado - pm_lado) > c2["max_diferencia_mercado"]:
            nombre = partido["local"] if lado == "local" else partido["visitante"]
            discrepancia = (f"el modelo da a {nombre} un {p_lado:.0%} de ganar y el mercado un {pm_lado:.0%}: "
                            "al modelo le falta información de este partido")
            break
    activos = set(cfg["mercados_activos"])
    selecciones = []

    for clave, (p_gana, p_dev) in probabilidades(lam_l, lam_v).items():
        mercado, seleccion, linea = clave
        if mercado not in activos:
            continue
        prob = prob_condicional(p_gana, p_dev)
        # Mezcla opcional con el mercado: la probabilidad final es una parte del modelo y otra del mercado.
        peso_mercado = cfg["modelo"].get("peso_mercado", 0.0)
        if peso_mercado and clave in mercado_justo:
            prob = (1 - peso_mercado) * prob + peso_mercado * mercado_justo[clave]
            p_gana = prob * (1 - p_dev)
        s = {
            "mercado": mercado, "seleccion": seleccion, "linea": linea,
            "prob": round(prob, 4), "p_gana": round(p_gana, 4), "p_devuelve": round(p_dev, 4),
            "cuota": None, "casa": None, "n_casas": 0,
            "cuota_justa": round((1 - p_dev) / p_gana, 3) if p_gana > 0 else None,
            "ventaja": None, "puntuacion": None, "estado": "no", "capa": 2, "motivo": "", "combinable": 0,
            "prob_mercado": round(mercado_justo[clave], 4) if clave in mercado_justo else None,
        }
        selecciones.append(s)
        lista = cuotas.get(clave, [])
        fuente = None
        if lista:
            casa, cuota, fuente = max(lista, key=lambda x: x[1])
            ventaja = p_gana * cuota + p_dev - 1
            s.update(cuota=cuota, casa=casa, ventaja=round(ventaja, 4),
                     n_casas=len({x[0] for x in lista if x[2] != "manual"}))

        # Capa 2: probabilidad
        if prob < c2["prob_min"]:
            s["motivo"] = f"probabilidad {prob:.0%}, mínimo {c2['prob_min']:.0%}"
            continue
        # Capa 3: datos del mercado
        ok3, texto3 = capa3(clave, lam_l, lam_v, hist_l, hist_v, c3)
        if not ok3:
            s["capa"], s["motivo"] = 3, texto3
            continue
        if not lista:
            # Solo vale la pena pedirte la cuota si una cuota realista podría pasar los filtros:
            # con valor (+ventaja mínima) y sin ser sospechosa, dentro del rango jugable.
            cj = s["cuota_justa"] or 0
            minima_con_valor = cj * (1 + c2["ventaja_min"])
            maxima_creible = cj * (1 + c2["ventaja_max_valida"])
            cuota_min_jugable = cc["cuota_min"] if prob >= cc["prob_min"] else c2["cuota_min"]
            if maxima_creible < cuota_min_jugable or minima_con_valor > c2["cuota_max"]:
                s["motivo"] = (f"cuota justa {cj:.2f}: ninguna cuota realista quedaría en el rango "
                               f"{cuota_min_jugable:.2f}–{c2['cuota_max']:.2f}")
                continue
            s["estado"] = "sin_cuota"
            s["motivo"] = f"no hay cuota disponible; si tu casa paga {minima_con_valor:.2f} o más, tiene valor"
            continue
        # Capa 2: cuota, casas, ventaja, mercado y estabilidad
        cuota, ventaja = s["cuota"], s["ventaja"]
        if c2["cuota_min"] <= cuota <= c2["cuota_max"]:
            tipo = "simple"
        elif (cc["cuota_min"] <= cuota <= cc["cuota_max"] and prob >= cc["prob_min"]
              and (not cc["solo_confianza_verde"] or comp["confianza"] == "verde")):
            tipo = "combinable"
        else:
            s["motivo"] = f"cuota {cuota:.2f} fuera del rango {c2['cuota_min']:.2f}–{c2['cuota_max']:.2f}"
            continue
        if fuente != "manual" and s["n_casas"] < c1["min_casas"]:
            s["motivo"] = f"solo {s['n_casas']} casas con cuota (mínimo {c1['min_casas']})"
            continue
        if ventaja < c2["ventaja_min"]:
            s["motivo"] = f"ventaja {ventaja:+.1%}, mínimo {c2['ventaja_min']:.0%}"
            continue
        if ventaja > c2["ventaja_max_valida"]:
            s["estado"] = "sospechosa"
            s["motivo"] = f"ventaja de {ventaja:.1%}: demasiado alta, probablemente falta información"
            continue
        pm = mercado_justo.get(clave)
        if pm is not None and abs(prob - pm) > c2["max_diferencia_mercado"]:
            s["motivo"] = f"el modelo da {prob:.0%} y el mercado {pm:.0%}: no coinciden"
            continue
        if p_gana * c2["factor_estabilidad"] * cuota + p_dev - 1 < 0:
            s["motivo"] = "la ventaja desaparece con un pequeño error del modelo"
            continue
        # Capa 4: puntuación
        s["puntuacion"] = puntuar(prob, ventaja, comp["confianza"], n_min, alineacion, cfg["puntuacion"])
        if s["puntuacion"] < c4["puntuacion_min"]:
            s["capa"], s["motivo"] = 4, f"puntuación {s['puntuacion']:.0f}, mínimo {c4['puntuacion_min']}"
            continue
        s["estado"], s["capa"] = "pasa", 5
        s["combinable"] = 1 if tipo == "combinable" else 0
        s["motivo"] = texto3 + ("; alineación confirmada" if alineacion else "; alineación pendiente")

    if discrepancia:
        for s in selecciones:
            es_resultado = s["mercado"] == "1X2" and s["seleccion"] in ("local", "visitante")
            s["estado"] = "descartada" if es_resultado else "no"
            s["capa"], s["motivo"], s["combinable"] = 2, discrepancia, 0
        return _veredicto("no", 2, discrepancia), selecciones, lambdas

    # "Casi pasa": tiene algo de valor y una probabilidad cercana al mínimo.
    for s in selecciones:
        if (s["estado"] == "no" and s["capa"] in (2, 3, 4) and s["ventaja"] is not None
                and s["ventaja"] >= 0.02 and s["prob"] >= c2["prob_min"] - 0.03):
            s["estado"] = "casi"

    # Capa 5: una sola selección por partido.
    pasan = sorted((s for s in selecciones if s["estado"] == "pasa"), key=lambda s: s["puntuacion"], reverse=True)
    for s in pasan[1:]:
        s["estado"], s["capa"], s["motivo"] = "no", 5, "otra selección de este partido tiene mejor puntuación"

    if pasan:
        if pasan[0]["combinable"]:
            return _veredicto("pasa", 5, f"pasa, pero su cuota ({pasan[0]['cuota']:.2f}) es baja: solo se juega "
                                         "dentro de una doble con otra selección"), selecciones, lambdas
        return _veredicto("pasa", 5, "pasa todos los filtros"), selecciones, lambdas
    casi = [s for s in selecciones if s["estado"] == "casi"]
    if casi:
        mejor = max(casi, key=lambda s: (s["capa"], s["prob"]))
        return _veredicto("casi", mejor["capa"], mejor["motivo"]), selecciones, lambdas
    if selecciones:
        mejor = max(selecciones, key=lambda s: (s["capa"], s["prob"]))
        return _veredicto("no", mejor["capa"], mejor["motivo"]), selecciones, lambdas
    return _veredicto("no", 2, "sin mercados activos"), selecciones, lambdas
