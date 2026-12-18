# ⚽ Gol: pronósticos de fútbol con probabilidades calibradas

Aplicación web que estima probabilidades para los próximos partidos de la **Premier League**
(1X2, marcadores más probables, más/menos de 2.5 goles y ambos anotan). Funciona **sin servidor**:
GitHub Actions descarga los datos, recalcula los modelos cada día y publica una web estática en
GitHub Pages.

> **Proyecto educativo/estadístico. No es asesoría de apuestas.**

El objetivo no es "adivinar el ganador", sino dar **probabilidades bien calibradas**: cuando el
modelo dice 60 %, debería ocurrir cerca del 60 % de las veces. La web muestra el rendimiento real
del modelo frente a tres puntos de comparación: un modelo ingenuo, uno basado solo en Elo y las cuotas de las casas de apuestas.

## Qué pronostica

| Mercado | Modelo | Qué muestra |
|---|---|---|
| Resultado (1X2), doble oportunidad, empate no válido | Dixon-Coles | Probabilidades frente a las de las casas de apuestas |
| Goles | Matriz de marcadores de Dixon-Coles | Distribución del total (0 a 6+), más/menos de 0.5 a 4.5, goles por equipo, ambos anotan, portería a cero, gana sin recibir gol, gana por 2+ y marcadores más probables |
| Córners, tarjetas amarillas, tiros, tiros a puerta | Modelo de conteo por equipo (binomial negativa) | Esperados por equipo, rango del 80 %, más/menos en 5 líneas y quién tendrá más |
| Primer tiempo | Modelo de conteo sobre goles al descanso | Resultado al descanso, gol en el 1.er tiempo, más/menos |

Cada mercado lleva una etiqueta **fiable / ≈ promedio / poco fiable** según el backtest: indica si el
modelo le gana o no al promedio de la liga en ese mercado. Córners y tarjetas tienen mucho más
azar que los goles, y la web lo dice en lugar de esconderlo.

El modelo de conteo (`pipeline/models/counts.py`) estima cuánto **genera** y cuánto **concede**
cada equipo en cada estadística, con más peso a lo reciente, y mide la sobredispersión: córners y
tarjetas varían más de lo que predice una Poisson. Para añadir otra estadística basta con agregarla
en `model.stats.markets` de `config/leagues.yaml`.

## ⭐ Top del día

Un ranking de los sucesos más probables de todos los próximos partidos (`pipeline/picks.py`).
Las reglas se ajustan en `picks` de `config/leagues.yaml`:

1. Solo líneas estándar del mercado, con probabilidad entre `min_prob` y `max_prob`.
2. Solo sucesos en los que el modelo supera en `min_lift` (5 puntos) a su **frecuencia en la
   liga**. "Más de 4.5 tiros a puerta" pasa casi siempre, así que un 88 % no dice nada del
   partido. Interesa lo que el modelo ve por encima de lo habitual.
3. Como máximo `per_match` sucesos por partido, de grupos distintos.
4. Los mercados marcados como poco fiables en el backtest quedan fuera.
5. **Corrección del sesgo de selección.** Al quedarse con los sucesos más probables se
   eligen justo aquellos en que el modelo más se pasó (la "maldición del ganador"). La
   probabilidad publicada se acerca a la frecuencia de la liga con un factor aprendido del
   backtest.

El mismo procedimiento se ejecuta semana a semana en el backtest. La web muestra cuántas
veces ocurrieron los sucesos del top, cuánto prometía el modelo y cuánto habría acertado el
promedio de la liga. También incluye una calculadora de combinadas, que impide mezclar dos
sucesos del mismo partido porque no son independientes.

> Que algo sea muy probable no lo convierte en buena apuesta: para ganar hay que acertar más
> que lo que implica la cuota, y el mercado suele estar mejor informado.

## 🎟️ Tickets simulados

Un experimento para comprobar si la estadística funciona de verdad, **sin cuotas ni dinero**
(`pipeline/tickets.py`, configuración en `tickets` de `config/leagues.yaml`):

- **Calidad antes que cantidad.** Un ticket solo lleva jugadas con probabilidad corregida
  ≥ `leg_min_prob` (80 %). Lleva tantos partidos como quepan sin que la probabilidad de
  acertarlo todo baje de `ticket_min_prob` (65 %), de 1 a `max_legs`. Si nada lo merece, no
  se arma ningún ticket.
- Cada estrategia tiene como mucho un ticket sin empezar, y dos estrategias nunca publican el
  mismo ticket. Las estrategias son *Seguro*, *Solo goles*, *Solo resultado*, *Córners y
  tiros* y *Lo que nadie imagina*. Esta última toma jugadas que la liga ve poco probables y el
  modelo sí, con al menos 15 puntos por encima; tiene umbrales propios.
- El backtest compara los tickets de 1 partido con los de varios. En los datos sintéticos, los
  de 1 partido se ganaron el 87 % de las veces y los de 3, el 56 %.
- Los tickets se **congelan antes de los partidos** en `data/tickets/log.jsonl`, un registro
  solo de añadido y encadenado con hashes. Cuando hay resultados se marcan como ganados,
  perdidos o anulados (partido aplazado).
- Las mismas estrategias se simulan semana a semana en el backtest. Así hay historial desde el
  primer día: tickets ganados frente a los anunciados, jugadas acertadas y rachas.

**Cómo aprende.** Hay dos capas de corrección que se reestiman en cada ejecución, a medida
que se juegan jornadas nuevas:

1. **Por tipo de jugada.** Si "Goles en el 1.er tiempo" promete 78 % y pasa 74 %, sus
   siguientes probabilidades se moderan hacia el promedio de la liga.
2. **Por estrategia.** Cada estrategia elige lo más extremo y por eso reintroduce
   exageración. Con los tickets que esa estrategia armó en temporadas anteriores se aprende
   su propio factor.

En el backtest sintético, sin estas correcciones los tickets *Seguro* anunciaban 58 % y se
ganaban 52 %. Con ellas, lo anunciado y lo ocurrido quedan dentro del margen de error.

## Cómo funciona

```
GitHub Actions (cada día a las 06:00 de Lima, y manual)
 fetch     football-data.co.uk: resultados por temporada + fixtures.csv (con caché)
 clean     fechas a UTC, nombres de equipos, validación de datos
 elo       rating Elo partido a partido (rating "antes del partido" → sin fuga de datos)
 evaluate  backtest walk-forward + evaluación de las predicciones ya publicadas
 train     Dixon-Coles con decaimiento temporal
 predict   probabilidades para los próximos 14 días + factores explicativos
 log       registro de predicciones (JSONL encadenado con hashes) → commit al repo
 export    web/data/*.json → GitHub Pages
```

| Archivo | Qué hace |
|---|---|
| `pipeline/sources/` | Adaptadores por fuente de datos (interfaz común) |
| `pipeline/models/elo.py` | Elo con localía, goleadas, regresión entre temporadas y ascendidos |
| `pipeline/models/dixon_coles.py` | Dixon-Coles con gradiente analítico, decaimiento temporal y regularización |
| `pipeline/evaluate.py` | Backtest walk-forward semanal y métricas (log loss, Brier, RPS, calibración) |
| `pipeline/prediction_log.py` | Registro auditable de predicciones |
| `pipeline/predict.py` | Predicciones y `key_factors` en lenguaje simple |
| `web/` | Web estática sin dependencias (HTML + CSS + JS) |
| `schemas/` | Contrato de datos (JSON Schema) entre el pipeline y la web |

## Puesta en marcha en GitHub

1. Sube el repositorio a GitHub (público, para tener Actions y Pages gratis).
2. **Settings → Pages → Source: GitHub Actions**.
3. **Actions → Actualizar pronósticos → Run workflow** para la primera ejecución.
   La primera vez descarga unas 13 temporadas (≈1 minuto); después usa la caché.
4. La web queda en `https://<usuario>.github.io/<repo>/`.

> GitHub desactiva los cron de repositorios sin actividad durante 60 días. Los commits diarios del
> registro de predicciones mantienen el repositorio activo durante la temporada; tras el parón de
> verano revisa que el workflow siga activo.

## Correrlo en local

Con [uv](https://docs.astral.sh/uv/) (recomendado):

```bash
uv sync
uv run pytest            # tests (no necesitan internet)
uv run python -m pipeline.run --no-log
python -m http.server -d web 8000   # abre http://localhost:8000
```

Sin uv: `python -m venv .venv`, activa el entorno e instala con
`pip install numpy pandas scipy pyyaml requests tzdata pytest jsonschema ruff`.

Opciones del pipeline: `--offline` (solo datos en caché) y `--no-log` (no escribe en el registro;
úsalo en local para no mezclar pruebas con las predicciones oficiales).

## Agregar una liga

Las ligas principales de football-data.co.uk se agregan solo con configuración. En
`config/leagues.yaml`, añade el id a `active` (por ejemplo `active: [E0, SP1]`). Ya está definida
LaLiga (`SP1`) como ejemplo. Otros códigos: `I1` Serie A, `D1` Bundesliga, `F1` Ligue 1, `E1`
Championship, `N1` Eredivisie, `P1` Primeira Liga.

Las ligas "extra" (Brasil, Argentina, México…) usan otro formato de archivo y necesitan un
adaptador nuevo en `pipeline/sources/`.

## Evaluación honesta

- **Walk-forward**: en cada semana de las temporadas de prueba, Dixon-Coles se reentrena solo con
  partidos anteriores. El Elo usa el rating previo a cada partido. Los tests de
  `tests/test_features.py` y `tests/test_models.py` verifican que cambiar resultados futuros no
  altera nada calculado antes.
- **Métricas**: log loss (principal), Brier, RPS y, solo como referencia, el porcentaje de acierto.
- **Comparación con el mercado**: probabilidades implícitas de las cuotas de cierre (Pinnacle
  cuando existen), sin margen. Lo normal es *no* superarlas; la meta es superar al modelo ingenuo
  y al de solo Elo, y acercarse al mercado.
- **Predicciones publicadas**: cada predicción se guarda antes del partido en
  `data/predictions/log.jsonl`. Cada línea lleva el hash de la anterior, así que modificar o borrar
  una predicción antigua rompe la cadena. En "Rendimiento" se evalúa la última predicción emitida
  antes de cada partido.

## Limitaciones

- Solo partidos de liga: no considera copas, lesiones ni alineaciones. Los días de descanso
  ignoran los partidos de copa.
- `fixtures.csv` de football-data.co.uk se actualiza un par de veces por semana; un partido
  reprogramado puede tardar en aparecer.
- Los ascendidos arrancan con una estimación aproximada (el nivel de los equipos más débiles).
- En córners, tarjetas y tiros, el local y el visitante se modelan como independientes, y no se
  tiene en cuenta al árbitro (que influye mucho en las tarjetas) porque `fixtures.csv` no lo trae.
- El modelo no usa xG todavía (ver hoja de ruta).

## Datos y licencias

Los datos de [football-data.co.uk](https://www.football-data.co.uk/) **no se suben al repositorio**
(`data/raw/` está en `.gitignore`); se guardan en la caché de Actions. Solo se publican datos
derivados: probabilidades, ratings y métricas. Revisa los términos de cada fuente antes de añadir
otras.

## Hoja de ruta

- **Fase 2**: xG (Understat) y variables de forma → LightGBM + calibración + ensamble con
  Dixon-Coles; pesos del ensamble elegidos en un tramo de validación separado.
- **Fase 3**: LaLiga, Serie A, Bundesliga y Ligue 1; Brasileirão como liga sin xG; football-data.org
  como fuente de fixtures de respaldo.
- **Fase 4**: PWA, filtros por fecha y Liga 1 Perú (con la altitud como variable).

## Licencia

MIT. Ver [LICENSE](LICENSE).
