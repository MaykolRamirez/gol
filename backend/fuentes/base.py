"""Caché de respuestas y control de consultas diarias de las APIs gratuitas."""
import json
import ssl
from datetime import datetime, timezone

import truststore

from .. import reloj
from ..db import fila, tx

# Usa los certificados de seguridad de Windows (evita errores CERTIFICATE_VERIFY_FAILED).
SSL_CONTEXTO = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


class SinPresupuesto(Exception):
    """Se agotaron las consultas permitidas hoy."""


class ErrorFuente(Exception):
    """La API respondió con un error o no se pudo conectar."""


def cache_leer(clave: str, ttl_minutos: float):
    with tx() as c:
        r = fila(c, "SELECT respuesta, guardado_en FROM cache_api WHERE clave=?", (clave,))
    if not r:
        return None
    edad = (reloj.ahora() - reloj.leer(r["guardado_en"])).total_seconds()
    if 0 <= edad < ttl_minutos * 60:
        return json.loads(r["respuesta"])
    return None


def cache_guardar(clave: str, datos) -> None:
    with tx() as c:
        c.execute(
            "INSERT OR REPLACE INTO cache_api(clave, respuesta, guardado_en) VALUES(?, ?, ?)",
            (clave, json.dumps(datos), reloj.iso()),
        )


def _fecha_utc() -> str:
    # Los planes gratuitos reinician el contador a las 00:00 UTC (hora real, no la del demo).
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def usadas_hoy(fuente: str) -> int:
    with tx() as c:
        r = fila(c, "SELECT usadas FROM consumo_api WHERE fecha=? AND fuente=?", (_fecha_utc(), fuente))
    return r["usadas"] if r else 0


def registrar_uso(fuente: str) -> None:
    with tx() as c:
        c.execute(
            "INSERT INTO consumo_api(fecha, fuente, usadas) VALUES(?, ?, 1) "
            "ON CONFLICT(fecha, fuente) DO UPDATE SET usadas=usadas+1",
            (_fecha_utc(), fuente),
        )
