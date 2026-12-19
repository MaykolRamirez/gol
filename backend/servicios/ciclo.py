"""Una actualización completa: datos, boletos, cuotas, alineaciones, análisis y boletos automáticos.

GitHub Actions la ejecuta cada hora (ver backend/ejecutar.py). Si una ejecución se salta,
la siguiente se pone al día sola.
"""
import json
import threading
import traceback

from .. import reloj
from ..db import guardar_estado, tx
from ..fuentes.base import ErrorFuente, SinPresupuesto
from . import analisis, automatico, boletos, mantenimiento, recolector, versiones

_candado = threading.Lock()


def ejecutar(motivo: str = "automático") -> dict:
    if not _candado.acquire(blocking=False):
        return {"ok": False, "avisos": ["Ya hay una actualización en curso."]}
    avisos: list[str] = []
    try:
        versiones.registrar_si_cambio()
        try:
            f = recolector.fuente()
        except ErrorFuente as e:
            f = None
            avisos.append(str(e))

        pasos = []
        if f:
            pasos += [("Partidos", lambda: recolector.cargar_partidos(f)),
                      ("Resultados", lambda: recolector.actualizar_resultados(f))]
        pasos.append(("Boletos", boletos.procesar))
        if f:
            pasos += [("Cuotas", lambda: recolector.guardar_cuotas(f)),
                      ("Cuotas extra", recolector.guardar_cuotas_odds_api),
                      ("Alineaciones", lambda: recolector.actualizar_alineaciones(f))]
        pasos += [("Análisis", analisis.analizar), ("Apuestas automáticas", automatico.apostar),
                  ("Boletos", boletos.procesar), ("Mantenimiento", mantenimiento.tareas_diarias)]

        for nombre, paso in pasos:
            try:
                resultado = paso()
                if isinstance(resultado, list):
                    avisos += [f"{nombre}: {x}" for x in resultado]
            except (SinPresupuesto, ErrorFuente) as e:
                avisos.append(f"{nombre}: {e}")
            except Exception as e:  # noqa: BLE001 - un paso con error no debe detener los demás
                traceback.print_exc()
                avisos.append(f"{nombre}: error inesperado ({e})")

        with tx() as c:
            guardar_estado(c, "ultimo_ciclo", reloj.iso())
            guardar_estado(c, "ultimos_avisos", json.dumps(avisos, ensure_ascii=False))
        print(f"[{reloj.iso()}] Actualización {motivo} terminada" + (f" con {len(avisos)} avisos" if avisos else ""))
        return {"ok": True, "avisos": avisos}
    finally:
        _candado.release()
