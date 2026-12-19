"""Boletos simulados: crear, bloquear al inicio, liquidar y anular. El historial nunca se borra."""
from datetime import timedelta

from .. import config, reloj
from ..db import fila, filas, tx
from ..motor import mercados
from ..motor import stake as mstake
from . import eventos, versiones

ABIERTOS = ("abierto", "en_juego")
LIQUIDADOS = ("ganado", "perdido", "devuelto")


class ErrorBoleto(Exception):
    pass


# ---------- Temporadas y bankroll ----------

def temporada_activa(c) -> dict:
    t = fila(c, "SELECT * FROM temporadas WHERE activa=1 ORDER BY id DESC LIMIT 1")
    if t:
        return t
    return crear_temporada(c, "Temporada 1")


def crear_temporada(c, nombre: str) -> dict:
    inicial = float(config.bankroll()["bankroll_inicial"])
    momento = reloj.iso()
    c.execute("UPDATE temporadas SET activa=0, fin=? WHERE activa=1", (momento,))
    tid = c.execute("INSERT INTO temporadas(nombre, inicio, bankroll_inicial, activa) VALUES(?, ?, ?, 1)",
                    (nombre, momento, inicial)).lastrowid
    c.execute("INSERT INTO bankroll_mov(temporada_id, fecha, tipo, monto, saldo, detalle) VALUES(?, ?, 'inicio', ?, ?, ?)",
              (tid, momento, inicial, inicial, "Bankroll virtual inicial"))
    return fila(c, "SELECT * FROM temporadas WHERE id=?", (tid,))


def saldo(c, temporada_id: int) -> float:
    r = fila(c, "SELECT saldo FROM bankroll_mov WHERE temporada_id=? ORDER BY id DESC LIMIT 1", (temporada_id,))
    return r["saldo"] if r else 0.0


def _movimiento(c, temporada_id: int, tipo: str, monto: float, boleto_id: int | None, detalle: str) -> None:
    nuevo = round(saldo(c, temporada_id) + monto, 2)
    c.execute("INSERT INTO bankroll_mov(temporada_id, fecha, tipo, monto, saldo, boleto_id, detalle) VALUES(?,?,?,?,?,?,?)",
              (temporada_id, reloj.iso(), tipo, round(monto, 2), nuevo, boleto_id, detalle))


def estado_apostador(c) -> dict:
    cfg = config.bankroll()
    t = temporada_activa(c)
    tid = t["id"]
    disponible = saldo(c, tid)
    en_juego = fila(c, "SELECT COALESCE(SUM(stake), 0) AS s FROM boletos WHERE temporada_id=? AND estado IN ('abierto','en_juego')", (tid,))["s"]
    capital = disponible + en_juego
    inicio_dia = reloj.iso(reloj.inicio_dia_local())
    de_hoy = filas(c, "SELECT stake FROM boletos WHERE temporada_id=? AND creado_en>=? AND estado!='anulado'", (tid, inicio_dia))
    previo = fila(c, "SELECT saldo FROM bankroll_mov WHERE temporada_id=? AND fecha<? ORDER BY id DESC LIMIT 1", (tid, inicio_dia))
    base_dia = previo["saldo"] if previo else capital
    ahora = reloj.ahora()

    pausa_hasta = None
    ultimos = filas(c, "SELECT estado, liquidado_en FROM boletos WHERE temporada_id=? AND estado IN ('ganado','perdido') "
                       "ORDER BY liquidado_en DESC LIMIT ?", (tid, cfg["racha_pausa"]))
    if len(ultimos) == cfg["racha_pausa"] and all(b["estado"] == "perdido" for b in ultimos):
        fin = reloj.leer(ultimos[0]["liquidado_en"]) + timedelta(hours=cfg["horas_pausa"])
        if fin > ahora:
            pausa_hasta = reloj.iso(fin)

    semana = fila(c, "SELECT COALESCE(SUM(ganancia), 0) AS g FROM boletos WHERE temporada_id=? AND liquidado_en>=? AND estado IN ('ganado','perdido','devuelto')",
                  (tid, reloj.iso(ahora - timedelta(days=7))))["g"]
    maximo = fila(c, "SELECT MAX(saldo) AS m FROM bankroll_mov WHERE temporada_id=?", (tid,))["m"] or capital
    reduccion = 0.5 if capital <= maximo * (1 - cfg["caida_reduccion"]) else 1.0

    return {
        "temporada": t,
        "saldo": round(disponible, 2),
        "en_juego": round(en_juego, 2),
        "capital": round(capital, 2),
        "apostado_hoy": round(sum(b["stake"] for b in de_hoy), 2),
        "boletos_hoy": len(de_hoy),
        "tope_diario": round(base_dia * cfg["tope_diario"], 2),
        "max_boletos": cfg["max_boletos_dia"],
        "pausa_hasta": pausa_hasta,
        "perdida_semana": round(semana, 2),
        "bloqueo_semanal": semana <= -cfg["tope_semanal_perdida"] * t["bankroll_inicial"],
        "reduccion": reduccion,
    }


# ---------- Crear ----------

def crear(seleccion_ids: list[int]) -> dict:
    ids = list(dict.fromkeys(int(i) for i in seleccion_ids))
    if len(ids) not in (1, 2):
        raise ErrorBoleto("Un boleto lleva 1 selección (simple) o 2 (doble).")
    cfg = config.bankroll()
    ahora = reloj.ahora()
    with tx() as c:
        est = estado_apostador(c)
        if est["pausa_hasta"]:
            raise ErrorBoleto("Pausa activa: perdiste 3 boletos seguidos. Podrás volver a apostar después de "
                              f"{reloj.leer(est['pausa_hasta']).astimezone(reloj.TZ_LOCAL):%d/%m %H:%M}.")
        if est["bloqueo_semanal"]:
            raise ErrorBoleto("Llegaste a la pérdida máxima semanal. Las apuestas se reactivan cuando salgas de ese límite.")
        if est["boletos_hoy"] >= est["max_boletos"]:
            raise ErrorBoleto(f"Ya hiciste {est['boletos_hoy']} boletos hoy, el máximo diario.")

        sels = []
        for sid in ids:
            s = fila(c, """SELECT s.*, p.fecha_utc, p.estado AS estado_partido, p.local, p.visitante
                           FROM selecciones s JOIN partidos p ON p.id=s.partido_id WHERE s.id=?""", (sid,))
            if not s:
                raise ErrorBoleto("Esa selección no existe. Actualiza la página.")
            if s["estado"] != "pasa":
                raise ErrorBoleto(f"Esta selección ya no pasa los filtros ({s['motivo']}). Actualiza la página.")
            if s["estado_partido"] != "NS" or reloj.leer(s["fecha_utc"]) <= ahora:
                raise ErrorBoleto("Ese partido ya empezó.")
            previo = fila(c, """SELECT b.id FROM boleto_items bi JOIN boletos b ON b.id=bi.boleto_id
                                WHERE bi.seleccion_id=? AND b.estado!='anulado'""", (sid,))
            if previo:
                raise ErrorBoleto(f"Ya apostaste a esta selección en el boleto #{previo['id']}.")
            sels.append(s)

        if len(sels) == 1:
            tipo = "simple"
            s = sels[0]
            if s["combinable"]:
                raise ErrorBoleto("Esta selección tiene cuota baja: solo se juega dentro de una doble.")
            monto = mstake.stake(s["p_gana"], s["p_devuelve"], s["cuota"], est["capital"], cfg, "simple", est["reduccion"])
        else:
            tipo = "doble"
            if sels[0]["partido_id"] == sels[1]["partido_id"]:
                raise ErrorBoleto("Una doble debe tener partidos distintos.")
            if not all(s["combinable"] for s in sels):
                raise ErrorBoleto("Las dos selecciones de una doble deben ser combinables.")
            pg, pd, cu = mstake.combinar([(s["p_gana"], s["p_devuelve"], s["cuota"]) for s in sels])
            monto = mstake.stake(pg, pd, cu, est["capital"], cfg, "doble", est["reduccion"])

        if monto <= 0:
            raise ErrorBoleto("El stake sugerido es 0: la ventaja ya no alcanza. Actualiza la página.")
        if est["apostado_hoy"] + monto > est["tope_diario"] + 1e-9:
            raise ErrorBoleto(f"Tope diario: llevas {est['apostado_hoy']:.2f} $ de {est['tope_diario']:.2f} $ "
                              f"y este boleto suma {monto:.2f} $.")

        cuota_total = 1.0
        for s in sels:
            cuota_total *= s["cuota"]
        tid = est["temporada"]["id"]
        bid = c.execute(
            "INSERT INTO boletos(temporada_id, tipo, stake, cuota_total, estado, version_filtros, creado_en) VALUES(?,?,?,?,?,?,?)",
            (tid, tipo, monto, round(cuota_total, 3), "abierto", versiones.actual(c), reloj.iso()),
        ).lastrowid
        for s in sels:
            c.execute("""INSERT INTO boleto_items(boleto_id, seleccion_id, partido_id, mercado, seleccion, linea, cuota_tomada, prob_modelo)
                         VALUES(?,?,?,?,?,?,?,?)""",
                      (bid, s["id"], s["partido_id"], s["mercado"], s["seleccion"], s["linea"], s["cuota"], s["prob"]))
        _movimiento(c, tid, "apuesta", -monto, bid, f"Boleto #{bid}")
        eventos.registrar(c, "boleto_creado", f"Boleto #{bid} ({tipo}): {monto:.2f} $ a cuota {cuota_total:.2f}")
    return obtener(bid)


# ---------- Bloquear y liquidar ----------

def _cuota_cierre(c, item: dict, inicio: str) -> float | None:
    r = fila(c, """SELECT MAX(cuota) AS q FROM cuotas WHERE id IN (
                     SELECT MAX(id) FROM cuotas WHERE partido_id=? AND mercado=? AND seleccion=? AND linea=?
                       AND tomada_en<=? AND fuente!='manual' GROUP BY casa)""",
             (item["partido_id"], item["mercado"], item["seleccion"], item["linea"], inicio))
    return r["q"] if r else None


def bloquear(c) -> None:
    ahora = reloj.iso()
    items = filas(c, """SELECT bi.*, p.fecha_utc FROM boleto_items bi
                        JOIN boletos b ON b.id=bi.boleto_id JOIN partidos p ON p.id=bi.partido_id
                        WHERE b.estado IN ('abierto','en_juego') AND bi.cierre_calculado=0 AND p.fecha_utc<=?""", (ahora,))
    for it in items:
        c.execute("UPDATE boleto_items SET cuota_cierre=?, cierre_calculado=1 WHERE id=?",
                  (_cuota_cierre(c, it, it["fecha_utc"]), it["id"]))
        c.execute("UPDATE boletos SET estado='en_juego', bloqueado_en=COALESCE(bloqueado_en, ?) WHERE id=? AND estado='abierto'",
                  (ahora, it["boleto_id"]))


def _resultado_item(it: dict, ahora) -> str | None:
    if it["estado_partido"] in mercados.FINALES and it["gl"] is not None and it["gv"] is not None:
        return mercados.resultado(it["mercado"], it["seleccion"], it["linea"], it["gl"], it["gv"])
    if it["estado_partido"] in mercados.ANULADOS:
        return "devuelve"
    if it["estado_partido"] in mercados.APLAZADOS and ahora - reloj.leer(it["fecha_utc"]) > timedelta(days=7):
        return "devuelve"
    return None


def liquidar(c) -> None:
    ahora = reloj.ahora()
    for b in filas(c, "SELECT * FROM boletos WHERE estado IN ('abierto','en_juego')"):
        items = filas(c, """SELECT bi.*, p.estado AS estado_partido, p.goles_local AS gl, p.goles_visitante AS gv,
                                   p.fecha_utc, p.local, p.visitante
                            FROM boleto_items bi JOIN partidos p ON p.id=bi.partido_id WHERE bi.boleto_id=?""", (b["id"],))
        resultados = []
        for it in items:
            r = _resultado_item(it, ahora)
            if r and it["resultado"] != r:
                c.execute("UPDATE boleto_items SET resultado=? WHERE id=?", (r, it["id"]))
            resultados.append(r)
        if "pierde" not in resultados and None in resultados:
            continue
        if "pierde" in resultados:
            pago = 0.0
        else:
            pago = b["stake"]
            for it, r in zip(items, resultados):
                pago *= it["cuota_tomada"] if r == "gana" else 1.0
        pago = round(pago, 2)
        estado = "perdido" if pago == 0 else ("devuelto" if abs(pago - b["stake"]) < 0.005 else "ganado")
        ganancia = round(pago - b["stake"], 2)
        c.execute("UPDATE boletos SET estado=?, ganancia=?, liquidado_en=?, bloqueado_en=COALESCE(bloqueado_en, ?) WHERE id=?",
                  (estado, ganancia, reloj.iso(), reloj.iso(), b["id"]))
        if pago > 0:
            _movimiento(c, b["temporada_id"], "pago", pago, b["id"], f"Pago del boleto #{b['id']}")
        partidos = ", ".join(f"{it['local']} {it['gl'] if it['gl'] is not None else '-'}-{it['gv'] if it['gv'] is not None else '-'} {it['visitante']}" for it in items)
        eventos.registrar(c, "liquidacion", f"Boleto #{b['id']} {estado} ({ganancia:+.2f} $): {partidos}")


def liquidar_selecciones(c) -> None:
    """También se resuelven las selecciones del panel aunque no se apostaran, para medir los filtros."""
    ahora = reloj.ahora()
    pendientes = filas(c, """SELECT s.id, s.mercado, s.seleccion, s.linea, p.estado AS estado_partido,
                                    p.goles_local AS gl, p.goles_visitante AS gv, p.fecha_utc
                             FROM selecciones s JOIN partidos p ON p.id=s.partido_id
                             WHERE s.resultado IS NULL AND p.fecha_utc<=?""", (reloj.iso(ahora),))
    for s in pendientes:
        r = _resultado_item(s, ahora)
        if r:
            c.execute("UPDATE selecciones SET resultado=? WHERE id=?", (r, s["id"]))
    # En una doble que ya se perdió, la otra pierna se completa cuando termina su partido.
    piernas = filas(c, """SELECT bi.id, bi.mercado, bi.seleccion, bi.linea, p.estado AS estado_partido,
                                 p.goles_local AS gl, p.goles_visitante AS gv, p.fecha_utc
                          FROM boleto_items bi JOIN boletos b ON b.id=bi.boleto_id JOIN partidos p ON p.id=bi.partido_id
                          WHERE bi.resultado IS NULL AND b.estado NOT IN ('abierto','en_juego')""")
    for it in piernas:
        r = _resultado_item(it, ahora)
        if r:
            c.execute("UPDATE boleto_items SET resultado=? WHERE id=?", (r, it["id"]))


def procesar() -> None:
    with tx() as c:
        bloquear(c)
        liquidar(c)
        liquidar_selecciones(c)


# ---------- Anular y consultar ----------

def anular(boleto_id: int, motivo: str) -> dict:
    motivo = (motivo or "").strip()
    if len(motivo) < 3:
        raise ErrorBoleto("Escribe el motivo de la anulación.")
    with tx() as c:
        b = fila(c, "SELECT * FROM boletos WHERE id=?", (boleto_id,))
        if not b:
            raise ErrorBoleto("Ese boleto no existe.")
        if b["estado"] == "anulado":
            raise ErrorBoleto("Ese boleto ya está anulado.")
        if b["estado"] in ABIERTOS:
            _movimiento(c, b["temporada_id"], "anulacion", b["stake"], b["id"], f"Devolución por anular el boleto #{b['id']}")
        elif b["ganancia"]:
            _movimiento(c, b["temporada_id"], "anulacion", -b["ganancia"], b["id"], f"Ajuste por anular el boleto #{b['id']}")
        c.execute("UPDATE boletos SET estado_previo=estado, estado='anulado', anulado_en=?, anulado_motivo=? WHERE id=?",
                  (reloj.iso(), motivo, boleto_id))
        eventos.registrar(c, "anulacion", f"Boleto #{boleto_id} anulado: {motivo}")
    return obtener(boleto_id)


def _con_items(c, boletos: list[dict]) -> list[dict]:
    for b in boletos:
        items = filas(c, """SELECT bi.*, p.local, p.visitante, p.fecha_utc, p.estado AS estado_partido,
                                   p.goles_local, p.goles_visitante, co.nombre AS competicion
                            FROM boleto_items bi JOIN partidos p ON p.id=bi.partido_id
                            LEFT JOIN competiciones co ON co.id=p.competicion_id WHERE bi.boleto_id=?""", (b["id"],))
        for it in items:
            it["descripcion"] = mercados.descripcion(it["mercado"], it["seleccion"], it["linea"], it["local"], it["visitante"])
            it["clv"] = (it["cuota_tomada"] / it["cuota_cierre"] - 1) if it["cuota_cierre"] else None
        b["items"] = items
    return boletos


def obtener(boleto_id: int) -> dict:
    with tx() as c:
        b = fila(c, "SELECT * FROM boletos WHERE id=?", (boleto_id,))
        return _con_items(c, [b])[0] if b else {}


def listar(estado: str | None = None, limite: int = 300) -> list[dict]:
    with tx() as c:
        if estado:
            bs = filas(c, "SELECT * FROM boletos WHERE estado=? ORDER BY id DESC LIMIT ?", (estado, limite))
        else:
            bs = filas(c, "SELECT * FROM boletos ORDER BY id DESC LIMIT ?", (limite,))
        return _con_items(c, bs)
