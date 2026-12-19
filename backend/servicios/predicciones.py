"""Predicciones: todo lo que la web propuso o casi propuso, y si se cumplió, se haya apostado o no.

El resultado se pone solo con el marcador real del partido. Si la API no trae el marcador,
puedes escribirlo tú (marcador manual) y la web resuelve las predicciones y los boletos.
"""
from datetime import timedelta

from .. import reloj
from ..db import fila, filas, tx
from ..motor import mercados
from . import boletos, eventos

GRUPOS = {
    "pasa": "Pasan (simples)",
    "doble": "Solo para dobles",
    "casi": "Casi pasan",
    "sospechosa": "Sospechosas",
    "sin_cuota": "Sin cuota",
    "descartada": "Descartadas por el mercado",
}
MINUTOS_PARA_MARCADOR = 120  # desde el inicio, para poder escribir el marcador a mano


def _grupo(s: dict) -> str:
    if s["estado"] == "pasa":
        return "doble" if s["combinable"] else "pasa"
    return s["estado"]


def _rendimiento(lista: list[dict]) -> dict:
    """Acierto real frente a la probabilidad media, y ROI apostando 1 unidad a cada una con cuota."""
    decididas = [s for s in lista if s["resultado"] in ("gana", "pierde")]
    con_cuota = [s for s in lista if s["resultado"] in ("gana", "pierde", "devuelve") and s["cuota"]]
    beneficio = sum((s["cuota"] - 1) if s["resultado"] == "gana" else (-1 if s["resultado"] == "pierde" else 0)
                    for s in con_cuota)
    con_mercado = [s for s in decididas if s.get("prob_mercado") is not None]
    return {
        "n": len(lista),
        "resueltas": len(decididas),
        "prob_mercado_media": sum(s["prob_mercado"] for s in con_mercado) / len(con_mercado) if con_mercado else None,
        "cumplidas": sum(s["resultado"] == "gana" for s in decididas),
        "acierto": sum(s["resultado"] == "gana" for s in decididas) / len(decididas) if decididas else None,
        "prob_media": sum(s["prob"] for s in decididas) / len(decididas) if decididas else None,
        "roi": beneficio / len(con_cuota) if con_cuota else None,
    }


def listar(dias: int = 7) -> dict:
    ahora = reloj.ahora()
    desde = reloj.iso(ahora - timedelta(days=dias))
    hasta = reloj.iso(ahora + timedelta(hours=24))
    with tx() as c:
        sels = filas(c, """
            SELECT s.id, s.partido_id, s.mercado, s.seleccion, s.linea, s.prob, s.prob_mercado, s.cuota, s.casa, s.ventaja, s.estado,
                   s.combinable, s.motivo, s.resultado, p.local, p.visitante, p.fecha_utc, p.estado AS estado_partido,
                   p.goles_local, p.goles_visitante, co.nombre AS competicion,
                   (SELECT bi.boleto_id FROM boleto_items bi JOIN boletos b ON b.id=bi.boleto_id
                     WHERE bi.seleccion_id=s.id AND b.estado!='anulado' LIMIT 1) AS boleto_id
            FROM selecciones s JOIN partidos p ON p.id=s.partido_id LEFT JOIN competiciones co ON co.id=p.competicion_id
            WHERE s.estado IN ('pasa','casi','sospechosa','sin_cuota','descartada') AND p.fecha_utc>=? AND p.fecha_utc<=?
            ORDER BY p.fecha_utc DESC, s.prob DESC""", (desde, hasta))
    limite_marcador = ahora - timedelta(minutes=MINUTOS_PARA_MARCADOR)
    for s in sels:
        s["grupo"] = _grupo(s)
        s["descripcion"] = mercados.descripcion(s["mercado"], s["seleccion"], s["linea"], s["local"], s["visitante"])
        terminado = s["estado_partido"] in mercados.FINALES | mercados.ANULADOS
        s["falta_marcador"] = not terminado and reloj.leer(s["fecha_utc"]) <= limite_marcador
    resumen = {g: {"nombre": nombre, **_rendimiento([s for s in sels if s["grupo"] == g])} for g, nombre in GRUPOS.items()}
    return {"dias": dias, "resumen": resumen, "predicciones": sels}


def guardar_marcador(partido_id: int, goles_local: int, goles_visitante: int) -> dict:
    """Marcador a los 90 minutos escrito a mano, solo si la API no lo trajo."""
    if not (0 <= goles_local <= 20 and 0 <= goles_visitante <= 20):
        raise boletos.ErrorBoleto("Escribe un marcador válido (de 0 a 20 goles por equipo).")
    with tx() as c:
        p = fila(c, "SELECT * FROM partidos WHERE id=?", (partido_id,))
        if not p:
            raise boletos.ErrorBoleto("Ese partido no existe.")
        if p["estado"] in mercados.FINALES:
            raise boletos.ErrorBoleto("Ese partido ya tiene su marcador oficial.")
        if reloj.leer(p["fecha_utc"]) > reloj.ahora() - timedelta(minutes=MINUTOS_PARA_MARCADOR):
            raise boletos.ErrorBoleto("Espera a que termine el partido (unas 2 horas después del inicio).")
        c.execute("UPDATE partidos SET estado='FT', goles_local=?, goles_visitante=?, marcador_manual=1, actualizado=? WHERE id=?",
                  (goles_local, goles_visitante, reloj.iso(), partido_id))
        eventos.registrar(c, "marcador_manual",
                          f"Marcador escrito a mano: {p['local']} {goles_local}-{goles_visitante} {p['visitante']}")
    boletos.procesar()
    return {"ok": True}
