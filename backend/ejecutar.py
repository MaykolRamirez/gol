"""Punto de entrada: lo que ejecuta GitHub Actions (y lo que puedes ejecutar en local).

    python -m backend.ejecutar                                   actualización completa (lo que corre cada hora)
    python -m backend.ejecutar marcador --id 456 --valor 2-1     marcador a mano del partido 456
    python -m backend.ejecutar anular --id 7 --motivo "error"    anula el ticket 7
    python -m backend.ejecutar exportar                          solo regenera web/data (sin consultar APIs)
    python -m backend.ejecutar importar --valor datos/laboratorio.db   pasa una base de datos local a estado/

Cada orden: reconstruye la base de datos desde estado/ → hace su trabajo → escribe web/data →
vuelve a guardar estado/. Si algo falla, estado/ no se toca y el comando termina con error.
"""
import argparse
import os
import sys
from pathlib import Path

from . import config, exportar, persistencia, reloj
from .servicios import ciclo, predicciones, recolector, tickets, versiones
from .servicios.errores import ErrorAccion


def _iniciar() -> None:
    persistencia.cargar()
    recolector.sincronizar_competiciones()
    versiones.registrar_si_cambio()


def _resumen_github(titulo: str, lineas: list[str]) -> None:
    ruta = os.getenv("GITHUB_STEP_SUMMARY")
    if ruta:
        with open(ruta, "a", encoding="utf-8") as fh:
            fh.write(f"### {titulo}\n\n" + "".join(f"- {x}\n" for x in lineas or ["Sin avisos."]) + "\n")


def _marcador(id_: int, valor: str) -> str:
    partes = valor.replace(" ", "").replace(":", "-").split("-")
    if len(partes) != 2 or not all(p.isdigit() for p in partes):
        raise ErrorAccion("Escribe el marcador como 2-1 (goles del local - goles del visitante).")
    predicciones.guardar_marcador(id_, int(partes[0]), int(partes[1]))
    return f"Marcador {partes[0]}-{partes[1]} guardado para el partido {id_}."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("accion", nargs="?", default="ciclo", choices=["ciclo", "marcador", "anular", "exportar", "importar"])
    parser.add_argument("--id", default="", help="partido (marcador) o ticket (anular)")
    parser.add_argument("--valor", default="", help="marcador o ruta a importar")
    parser.add_argument("--motivo", default="", help="motivo de la anulación")
    args = parser.parse_args(argv)
    print(f"Laboratorio de Pronósticos · modo {config.MODO} · {args.accion} · {reloj.iso()}")

    if args.accion == "importar":
        persistencia.importar_bd(Path(args.valor))
        print(f"Importado {args.valor} en {config.DIR_ESTADO}")
        return 0

    try:
        _iniciar()
        if args.accion == "ciclo":
            r = ciclo.ejecutar("GitHub Actions" if os.getenv("GITHUB_ACTIONS") else "local")
            mensaje = f"Actualización terminada con {len(r['avisos'])} avisos."
            _resumen_github("Avisos de la actualización", r["avisos"])
            for a in r["avisos"]:
                print(f"  aviso: {a}")
        elif args.accion in ("marcador", "anular"):
            if not args.id.strip().isdigit():
                raise ErrorAccion(f"Falta el número (id) para «{args.accion}».")
            id_ = int(args.id)
            if args.accion == "marcador":
                mensaje = _marcador(id_, args.valor)
            else:
                tickets.anular(id_, args.motivo)
                mensaje = f"Ticket #{id_} anulado: {args.motivo}"
        else:
            mensaje = "Datos de la web regenerados."
        exportar.todo()
        persistencia.guardar()
    except (ErrorAccion, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        _resumen_github("No se pudo completar la acción", [str(e)])
        return 1
    print(mensaje)
    _resumen_github("Resultado", [mensaje])
    return 0


if __name__ == "__main__":
    sys.exit(main())
