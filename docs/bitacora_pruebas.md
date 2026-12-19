# Bitácora de pruebas

Anota aquí cada ajuste y cada revisión. Así sabremos qué cambió y por qué cuando revisemos los resultados.

## Cómo evaluar (desde la v2, solo estadística)

- **Semana 1 (prueba técnica):** no juzgues el modelo todavía. Revisa que lleguen los partidos y las
  estadísticas (córners, faltas...), que los pronósticos y tickets se resuelvan bien y que no haya avisos.
- **Semanas 2 a 6 (primera lectura):** en Rendimiento, mira si "Pasan" acierta más que la liga y si la
  calibración se parece a la del backtest.
- **Desde 200 pronósticos resueltos (evaluación seria):** decide con acierto frente a la liga, Brier,
  calibración por mercado y las variantes en sombra.
- Cambia los umbrales como mucho una vez al mes y anótalo abajo.

## Ajustes de filtros

| Fecha | Versión | Qué se cambió | Por qué | Resultado después |
|---|---|---|---|---|
| | v1.0 | Configuración inicial (con cuotas) | | |
| 24/11/2026 | v1.0 | Ninguno (backtest de 4 temporadas) | Comprobar si hay ventaja | Mejor cuota entre casas: ROI +6,7 %, CLV +0,4 %. Una sola casa: ROI 0 %, CLV −1,8 %. Se mantienen los filtros. |
| 19/12/2026 | v1.0 | Paso a GitHub Actions + Pages. `boletos_automaticos: true` | Que funcione sin la computadora encendida | Los boletos 1 a 7 son de la etapa manual. |
| 19/12/2026 | v2.0 | **Sin cuotas.** Pronósticos solo con estadística, mercados nuevos (córners, faltas, tarjetas, tiros, doble oportunidad), lift sobre la liga en vez de ventaja, tickets sin dinero y variantes en sombra. Los boletos 1 a 7 pasan al Archivo (Temporada 1). | Las cuotas dependen de la región y de la casa; se quiere medir el poder real de la estadística | Ver el backtest de abajo. |

### Backtest de la v2.0 (19/12/2026)

7 ligas, temporadas 2022-23 a 2025-26, cada partido solo con los anteriores de su temporada.

| Configuración | Pasan | Prob. media | Acierto real | Liga | Mejora del Brier frente a la liga | Tickets (anunciado → real) |
|---|---|---|---|---|---|---|
| Modelo sin corregir (suavizado 4) | 43.393 | 81 % | 77 % | 68 % | +4,2 % | 71 % → 61 % |
| **Elegida:** suavizado de estadísticas 10, confianza 0,75 (goles 0,6, ambos marcan 0,5) | 17.188 | 80 % | 82 % | 70 % | +11,0 % | 73 % → 75 % |

- El modelo sin corregir exageraba unos 5 puntos; acercar su probabilidad a la de la liga la deja bien calibrada.
- Mercados más fuertes: resultado, doble oportunidad, faltas y tiros. Más flojos: goles y ambos marcan
  (casi no saben más que la liga) y córners.
- Las cuotas de cierre siguen prediciendo mejor que el modelo en resultado y 2.5 goles (Brier 0,192 frente a
  0,214): el mercado sabe cosas que la estadística no ve (bajas, motivación...).

## Ideas pendientes

- **Fase 2 (cuando haya ≥ 200 resultados por mercado):** corrección automática de la calibración por
  mercado, mensual y con versión nueva de filtros.
- **ClubElo** para el modelo de copas (muchos "pocos datos" en Champions).

## Revisión mensual

### Mes 1
- Pronósticos resueltos (pasan):
- Acierto real frente a la liga:
- Mejora del Brier:
- Tickets por estrategia (anunciado → real):
- ¿Alguna variante en sombra supera claramente a la oficial?
- ¿Hubo errores de datos o de resolución?
- ¿Qué ajustar?
