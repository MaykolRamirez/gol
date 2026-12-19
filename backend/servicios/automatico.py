"""Boletos automáticos: lo que pasa los 5 filtros se apuesta solo (con el bankroll virtual).

Sustituye al botón "Apostar". Además de funcionar sin nadie delante, mide el sistema tal cual,
sin que influya qué jugadas habrías elegido tú. Se aplican las mismas reglas de dinero que a
mano (stake con Kelly, tope diario, máximo de boletos, pausas y bloqueos): boletos.crear las
comprueba y, si una regla lo impide, la jugada queda sin boleto con su motivo.

Se desactiva con "boletos_automaticos": false en config/bankroll.json.
"""
import json

from .. import config
from ..db import guardar_estado, tx
from . import boletos, panel


def apostar() -> list[str]:
    if not config.bankroll().get("boletos_automaticos", True):
        return []
    p = panel.construir()
    candidatos = [[s["id"]] for s in p["simples"] if not s["boleto_id"]]  # ya vienen por probabilidad
    if p["doble"]:
        candidatos.append([s["id"] for s in p["doble"]["selecciones"]])
    creados, motivos = [], {}
    for ids in candidatos:
        try:
            creados.append(boletos.crear(ids)["id"])
        except boletos.ErrorBoleto as e:
            for i in ids:
                motivos[str(i)] = str(e)
    with tx() as c:
        guardar_estado(c, "auto_motivos", json.dumps(motivos, ensure_ascii=False))
    if creados:
        print(f"Boletos automáticos creados: {', '.join(f'#{b}' for b in creados)}")
    return []  # los boletos nuevos quedan en eventos; no son avisos
