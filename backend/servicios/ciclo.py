"""Una actualización completa: partidos, resultados, estadísticas, análisis y tickets.

GitHub Actions la ejecuta cada hora (ver backend/ejecutar.py). Si una ejecución se salta,
la siguiente se pone al día sola.
"""
import json
import threading
import traceback

from .. import reloj
from ..db import guardar_estado, tx
from ..fuentes.base import ErrorFuente, SinPresupuesto
from . import analisis, estadisticas, mantenimiento, recolector, resultados, tickets, versiones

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
        pasos.append(("Estadísticas", estadisticas.cargar))
        pasos.append(("Resolver", resultados.resolver))
        if f:
            pasos.append(("Alineaciones", lambda: recolector.actualizar_alineaciones(f)))
        pasos += [("Análisis", analisis.analizar), ("Tickets", tickets.generar),
                  ("Mantenimiento", mantenimiento.tareas_diarias)]

        for nombre, paso in pasos:
            try:
                resultado = paso()
                if isinstance(resultado, list) and nombre != "Tickets":
                    avisos += [f"{nombre}: {x}" for x in resultado]
                elif nombre == "Tickets" and resultado:
                    print(f"Tickets creados: {', '.join(f'#{t}' for t in resultado)}")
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
