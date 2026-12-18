# Prompt del proyecto: Pronosticador de Fútbol (web + GitHub Actions)

> Copia todo este documento como prompt para un asistente de IA o úsalo como especificación inicial del repositorio.

---

## Rol y contexto

Actúa como un ingeniero de software y científico de datos senior. Vas a construir, desde cero y paso a paso, un proyecto open source alojado en GitHub: una **aplicación web que pronostica resultados de partidos de fútbol**. Funciona **sin servidor propio** y **solo con herramientas gratuitas**. Todo el procesamiento (descarga de datos, entrenamiento, predicción y despliegue) corre en **GitHub Actions**, y la web se publica en **GitHub Pages**.

Explica cada decisión técnica, escribe código limpio y probado, y avanza por fases. Al final de cada fase, el proyecto debe quedar funcional.

---

## 1. La idea

El fútbol tiene un componente grande de azar: lesiones de último minuto, expulsiones, errores arbitrales o "días malos". Aun así, muchos equipos **repiten patrones**: rinden distinto de local y de visita, se cansan con partidos seguidos, sufren contra cierto estilo de rival, mantienen rachas, etc. Esos patrones se pueden medir.

El objetivo **no es adivinar el ganador**. El objetivo es **estimar probabilidades bien calibradas** para cada partido:

- Victoria local / Empate / Victoria visitante (1X2)
- Marcador más probable y distribución de marcadores
- Más/menos de 2.5 goles
- Ambos equipos anotan (BTTS)

Un buen modelo no acierta siempre. Es aquel que, cuando dice "60%", acierta alrededor del 60% de las veces.

---

## 2. Objetivos concretos

1. Actualizar los datos y las predicciones **automáticamente cada día** con GitHub Actions (cron).
2. Publicar una **web estática, rápida y responsiva** con:
   - Los próximos partidos y sus probabilidades.
   - La ficha de cada equipo: forma reciente, rating Elo histórico, rendimiento de local y de visita.
   - Una sección de **rendimiento histórico del modelo**, con aciertos reales, métricas y calibración, para mostrar con honestidad qué tan bueno es.
3. Guardar **cada predicción emitida antes del partido**, para poder auditarla después (el historial de git sirve de registro).
4. Medir el modelo con **backtesting sin fuga de datos** y compararlo contra las **probabilidades implícitas de las casas de apuestas**, que son el punto de referencia más exigente.
5. Diseñar todo para que sea **extensible**: agregar una liga nueva debe ser cuestión de configuración.

**Fuera de alcance:** apuestas reales, cuentas de usuario y backend con base de datos en servidor. La web incluirá un aviso: *"Proyecto educativo/estadístico. No es asesoría de apuestas."*

---

## 3. Arquitectura

```
┌─────────────────────── GitHub Actions (cron diario + manual) ───────────────────────┐
│ 1. fetch     → descarga resultados, fixtures, cuotas y xG (APIs/CSV gratuitos)        │
│ 2. clean     → normaliza nombres de equipos, fechas y zonas horarias                  │
│ 3. features  → calcula Elo, forma, xG rolling, descanso, local/visita...              │
│ 4. train     → reentrena o actualiza los modelos (solo si hay datos nuevos)           │
│ 5. predict   → genera JSON de predicciones para los próximos partidos                 │
│ 6. evaluate  → compara las predicciones pasadas con los resultados reales             │
│ 7. commit    → guarda datos y JSON en el repo                                         │
│ 8. build     → compila el frontend estático                                           │
│ 9. deploy    → publica en GitHub Pages                                                │
└──────────────────────────────────────────────────────────────────────────────────────┘
                                         │
                                         ▼
                 Web estática (GitHub Pages) que lee los archivos JSON
```

Principios:
- **Datos como archivos versionados** (CSV/Parquet/DuckDB pequeños) dentro del repo, o en una rama `data` aparte para no inflar `main`.
- **Idempotencia**: correr el pipeline dos veces el mismo día no debe duplicar ni romper nada.
- **Tolerancia a fallos**: si una fuente falla, se usa la última versión buena y se registra una advertencia, sin tumbar el despliegue.

---

## 4. Herramientas gratuitas a usar

### Infraestructura
| Necesidad | Herramienta | Por qué |
|---|---|---|
| Repositorio y CI/CD | **GitHub + GitHub Actions** | Gratis e ilimitado en repos públicos |
| Hosting web | **GitHub Pages** | Gratis, con HTTPS y despliegue desde Actions |
| Secretos (API keys) | **GitHub Secrets** | Nunca se escriben claves en el código |
| Dependencias | **Dependabot** | Actualizaciones automáticas |
| Calidad de código | **pre-commit**, **Ruff** (lint + formato), **mypy** opcional | Rápidos y estándar |
| Tests | **pytest** | Pruebas del pipeline y del modelo |

### Datos (verificar términos de uso y límites de cada fuente)
| Fuente | Qué aporta |
|---|---|
| **football-data.co.uk** | CSV históricos de muchas ligas, con resultados, tiros y **cuotas de cierre**. Es la base para entrenar y comparar. |
| **football-data.org** (plan gratuito) | API REST de fixtures y resultados, con límite de peticiones por minuto |
| **API-Football** (plan gratuito) | Alineaciones, lesiones y estadísticas, con límite diario de peticiones |
| **openfootball** (GitHub) | Calendarios y resultados en formato abierto |
| **soccerdata** (librería Python) | Acceso unificado a fuentes como Understat o FBref para xG. Respetar sus términos y usar caché. |

Usa una capa de **adaptadores por fuente** (`sources/*.py`) con una interfaz común. Así cambiar de proveedor no afecta al resto del pipeline.

### Ciencia de datos (Python 3.12)
| Necesidad | Herramienta |
|---|---|
| Gestión del entorno | **uv** (rápido, con lockfile reproducible) |
| Manipulación de datos | **pandas** o **Polars** |
| Almacenamiento analítico local | **DuckDB** + **Parquet** |
| Modelos estadísticos | **penaltyblog** (Poisson, Dixon-Coles, ratings) o implementación propia con **SciPy** |
| Machine learning | **scikit-learn**, **LightGBM** |
| Calibración y métricas | `sklearn.calibration`, log loss, Brier score |
| Optimización de hiperparámetros | **Optuna** (local, no en cada ejecución del cron) |
| Validación de datos | **Pandera** o **Pydantic** |
| Seguimiento de experimentos (opcional) | **MLflow** local |

### Frontend
| Necesidad | Herramienta |
|---|---|
| Framework | **Astro** (sitio estático rápido) o **Vite + React/Svelte** |
| Estilos | **Tailwind CSS** |
| Gráficos | **Chart.js** u **Observable Plot** |
| Escudos y banderas | Solo recursos con licencia libre, o iniciales del equipo como respaldo |

---

## 5. El modelo, por capas

### Capa 1: base estadística
1. **Rating Elo** por equipo, con ventaja de localía y ajuste por diferencia de goles. Se actualiza partido a partido.
2. **Modelo Dixon-Coles** (Poisson bivariado corregido para marcadores bajos):
   - Estima la **fuerza de ataque y de defensa** de cada equipo, más la ventaja de local.
   - Aplica **decaimiento temporal** (ponderación exponencial) para que lo reciente pese más.
   - Produce una matriz de probabilidades de marcadores, de la que salen 1X2, over/under y BTTS.

### Capa 2: patrones como variables (features)
Calcular **solo con información disponible antes del partido**:
- Forma: puntos, goles a favor y en contra, y xG a favor y en contra en los últimos 3, 5 y 10 partidos (rolling).
- Rendimiento separado de **local** y de **visita**.
- Diferencia de Elo y de fuerza Dixon-Coles entre ambos equipos.
- **Días de descanso** y partidos en los últimos 14 días (fatiga, copas, torneos internacionales).
- Rendimiento contra rivales de la parte alta y de la parte baja de la tabla.
- Rachas: partidos seguidos sin perder, sin ganar o con la portería a cero.
- Historial directo (head-to-head), con **poco peso** y regularizado.
- Contexto: jornada, posición en la tabla y presión (descenso, título, clasificación).
- Opcional, fase 3: **probabilidades implícitas de las cuotas** como variable, en un modelo separado.

Modelo combinador: **LightGBM multiclase** o **regresión logística multinomial**, seguido de **calibración** (isotónica o Platt).

### Capa 3: ajustes de último momento (fase 3)
- Si hay alineaciones o lesiones disponibles (API-Football), ajustar según la ausencia de jugadores clave. Usar minutos jugados o contribución a goles y xG como proxy de importancia.
- Ajuste manual opcional mediante un archivo `overrides.yaml` editable por el mantenedor.

### Ensamble
La predicción final será un **promedio ponderado** de Dixon-Coles y LightGBM. Los pesos se eligen en validación.

---

## 6. Evaluación (obligatoria y honesta)

- **Backtesting walk-forward**: entrenar hasta la temporada N y predecir N+1, avanzando por bloques o jornadas. **Prohibida la fuga de datos**: ninguna variable puede usar información posterior al inicio del partido.
- **Métricas**: log loss (principal), Brier score, Ranked Probability Score (RPS) y accuracy solo como referencia.
- **Curvas de calibración** (reliability diagrams).
- **Puntos de comparación**:
  1. Modelo ingenuo (frecuencias históricas de la liga).
  2. Solo Elo.
  3. **Cuotas de las casas de apuestas** sin margen (probabilidades implícitas normalizadas).
- Publicar estas métricas en la web, en la sección "Rendimiento del modelo", y actualizarlas automáticamente.

---

## 7. Estructura del repositorio

```
futbol-predictor/
├─ .github/
│  ├─ workflows/
│  │  ├─ update.yml        # cron diario: fetch → predict → commit → deploy
│  │  ├─ ci.yml            # lint + tests en cada push/PR
│  │  └─ retrain.yml       # reentrenamiento completo semanal o manual
│  └─ dependabot.yml
├─ config/
│  ├─ leagues.yaml         # ligas activas, fuentes, temporadas
│  ├─ team_aliases.yaml    # normalización de nombres de equipos
│  └─ overrides.yaml       # ajustes manuales opcionales
├─ pipeline/
│  ├─ sources/             # adaptadores por fuente de datos
│  ├─ fetch.py
│  ├─ clean.py
│  ├─ features.py
│  ├─ models/
│  │  ├─ elo.py
│  │  ├─ dixon_coles.py
│  │  └─ gbm.py
│  ├─ train.py
│  ├─ predict.py
│  ├─ evaluate.py
│  └─ export.py            # genera los JSON para la web
├─ data/
│  ├─ raw/                 # datos descargados (cache)
│  ├─ processed/           # parquet / duckdb
│  └─ predictions/         # histórico de predicciones emitidas (una por fecha)
├─ models/                 # modelos serializados (pequeños)
├─ notebooks/              # exploración y análisis
├─ tests/
├─ web/                    # frontend (Astro o Vite)
│  └─ public/data/         # JSON consumidos por la web
├─ pyproject.toml          # gestionado con uv
├─ uv.lock
├─ .pre-commit-config.yaml
├─ LICENSE                 # MIT
└─ README.md
```

---

## 8. Formato de salida (contrato de datos para la web)

`web/public/data/predictions.json`:
```json
{
  "generated_at": "2026-12-18T11:00:00Z",
  "model_version": "1.0.0",
  "matches": [
    {
      "id": "PER1-2026-12-20-ALI-UNI",
      "league": "Liga 1 Perú",
      "kickoff": "2026-12-20T20:00:00Z",
      "home": "Alianza Lima",
      "away": "Universitario",
      "probs": { "home": 0.41, "draw": 0.29, "away": 0.30 },
      "expected_goals": { "home": 1.32, "away": 1.08 },
      "top_scores": [["1-1", 0.13], ["1-0", 0.11], ["2-1", 0.09]],
      "over_2_5": 0.44,
      "btts": 0.51,
      "key_factors": ["Local invicto en 8 partidos", "Visitante con 3 días de descanso"]
    }
  ]
}
```
También: `teams/{team}.json` (forma, Elo histórico) y `performance.json` (métricas y calibración).

El campo `key_factors` debe explicar en lenguaje simple **por qué** el modelo da esas probabilidades. Se puede obtener, por ejemplo, con la importancia de las variables o con valores SHAP del propio LightGBM.

---

## 9. GitHub Actions: requisitos

- `update.yml`: `schedule` con cron diario (indicar la hora en UTC; Perú es UTC-5) y `workflow_dispatch` para correrlo a mano.
- Caché de dependencias (`astral-sh/setup-uv` con cache) y de datos crudos (`actions/cache`).
- `concurrency` para evitar dos ejecuciones simultáneas.
- Permisos mínimos (`contents: write`, `pages: write`, `id-token: write`).
- Commit automático solo si hay cambios.
- Despliegue con `actions/upload-pages-artifact` + `actions/deploy-pages`.
- Si algo falla, el workflow debe mostrar un resumen claro en `$GITHUB_STEP_SUMMARY`.
- Tener en cuenta: GitHub desactiva los cron en repos sin actividad durante 60 días, y los horarios del cron pueden retrasarse algunos minutos.

---

## 10. Fases de desarrollo

**Fase 1: MVP (de punta a punta)**
- Una sola liga.
- Datos históricos de football-data.co.uk.
- Elo + Dixon-Coles.
- `predictions.json` y una web simple con la tabla de próximos partidos y sus probabilidades.
- Workflow diario funcionando y desplegado en GitHub Pages.

**Fase 2: modelo serio**
- Variables de forma, descanso, local/visita y xG.
- LightGBM + calibración + ensamble.
- Backtesting walk-forward y comparación contra las cuotas.
- Página "Rendimiento del modelo" y fichas de equipo.

**Fase 3: más contexto**
- Varias ligas configurables.
- Alineaciones y lesiones.
- `key_factors` explicables.
- Registro histórico de predicciones frente a resultados, con gráficos.

**Fase 4: pulido**
- PWA (instalable en el móvil), modo oscuro, filtros por liga y fecha.
- Tests más completos y documentación de contribución.

---

## 11. Criterios de calidad

- Código tipado, modular, con docstrings y tests para las funciones críticas (sobre todo `features.py`, para evitar fuga de datos).
- Reproducibilidad: semillas fijas, `uv.lock` y versionado del modelo.
- Un README claro que incluya: qué es, cómo funciona, cómo correrlo localmente, cómo agregar una liga, limitaciones y aviso legal.
- Nunca subir claves ni datos con licencia restrictiva.
- Transparencia: mostrar siempre la incertidumbre y el rendimiento real del modelo.

---

## 12. Lo que espero de ti (asistente)

1. Empieza por la **Fase 1** y entrega los archivos completos, no fragmentos sueltos.
2. Antes de escribir código, confirma la liga inicial y la fuente de datos.
3. Explica brevemente cada componente y cómo probarlo en local.
4. Señala riesgos: límites de las API, cambios en las fuentes, fuga de datos y sobreajuste.
5. Propón mejoras al terminar cada fase.
