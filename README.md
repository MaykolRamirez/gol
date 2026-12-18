# ⚽ Gol: pronósticos de fútbol con probabilidades calibradas

Aplicación web que estima probabilidades para los próximos partidos de la **Premier League**
(1X2, marcadores más probables, más/menos de 2.5 goles y ambos anotan). Funciona **sin servidor**:
GitHub Actions descarga los datos, recalcula los modelos cada día y publica una web estática en
GitHub Pages.

> **Proyecto educativo/estadístico. No es asesoría de apuestas.**

El objetivo no es "adivinar el ganador", sino dar **probabilidades bien calibradas**: cuando el
modelo dice 60 %, debería ocurrir cerca del 60 % de las veces. La web muestra el rendimiento real
del modelo frente a tres puntos de comparación: un modelo ingenuo, uno basado solo en Elo y las cuotas de las casas de apuestas.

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
