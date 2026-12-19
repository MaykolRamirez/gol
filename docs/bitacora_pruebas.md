# Bitácora de pruebas

Anota aquí cada día de prueba y cada ajuste. Así sabremos qué cambió y por qué cuando revisemos los resultados.

## Cómo evaluar

- **Semana 1 (prueba técnica):** no juzgues el modelo todavía. Revisa que los datos lleguen, que los boletos se bloqueen al empezar y que se liquiden bien.
- **Semanas 2 a 4 (primera lectura):** mira el CLV y si "Pasan" rinde mejor que "Casi pasan" en Rendimiento.
- **Semanas 5 a 12 (evaluación seria):** con 200 selecciones o más, decide con ROI, CLV y calibración.
- Cambia los umbrales como mucho una vez por semana y anótalo abajo.

## Registro diario

| Fecha | Boletos | Resultado | Avisos o errores | Notas |
|---|---|---|---|---|
| | | | | |

## Ajustes de filtros

| Fecha | Versión | Qué se cambió | Por qué | Resultado después |
|---|---|---|---|---|
| | v1.0 | Configuración inicial | | |
| 24/11/2026 | v1.0 | Ninguno (backtest de 4 temporadas) | Comprobar si hay ventaja | Mejor cuota entre casas: ROI +6,7 %, CLV +0,4 %. Una sola casa: ROI 0 %, CLV −1,8 %. Se mantienen los filtros. |
| 19/12/2026 | v1.0 | Paso a GitHub Actions + Pages. `boletos_automaticos: true` en bankroll.json (versión nueva de filtros) | Que funcione sin la computadora encendida y medir el sistema sin elegir a mano | Los boletos 1 a 7 son de la etapa manual; desde aquí se apuestan solos. |

## Ideas pendientes para la evaluación del mes

- **Exigir la comprobación del mercado para que una selección pase** (01/12/2026). Las de "Menos de 3.5 goles" y las de cuota manual no tienen probabilidad de mercado y se saltan ese filtro. El 29/11, 3 "Menos de 3.5" al ~75 % acertaron 1 de 3. Revisar con más datos si las selecciones sin comprobación rinden peor.
- **"Casi pasan" rinde mejor que "Pasan"** al 01/12 (29 frente a 6 resueltas). Comprobar si se mantiene con más volumen.
- **ClubElo** para el modelo de copas (muchos "pocos datos" en Champions).

## Revisión semanal

### Semana 1
- Boletos jugados:
- ROI:
- CLV medio:
- Pasan frente a casi pasan:
- ¿Hubo errores de datos o de liquidación?
- ¿Qué ajustar?
