# Laboratorio de Pronósticos

Pronostica partidos de fútbol **solo con estadística**: quién gana, doble oportunidad, goles, ambos
marcan, córners, faltas, tarjetas amarillas, tiros y tiros a puerta. No usa cuotas ni dinero. Guarda
cada pronóstico y cada ticket en un historial para medir con datos si la estadística predice de verdad.

Funciona **sin servidor y sin tu computadora encendida**: GitHub Actions descarga los datos y analiza
cada hora, y la web se publica en GitHub Pages.

> Un partido tiene mucho de suerte. La pregunta que responde este laboratorio es si los equipos repiten
> lo suficiente (córners, faltas, goles...) para acertar más que "lo habitual en esa liga".

## Cómo funciona

```
GitHub Actions (cada hora, y cuando quieras desde la pestaña Actions)
 cargar        estado/*.jsonl → base de datos de trabajo (SQLite temporal)
 partidos      football-data.org: calendario y resultados de la temporada actual
 estadísticas  football-data.co.uk: córners, faltas, tarjetas y tiros de cada partido jugado
 resolver      pone "se cumplió / no se cumplió" a pronósticos y tickets
 análisis      modelos de goles y de conteo + 5 capas de filtros, partidos de las próximas 24 horas
 tickets       arma los tickets del día con los pronósticos más seguros
 exportar      web/data/*.json → GitHub Pages
 guardar       base de datos → estado/*.jsonl → commit del bot
```

- **El historial vive en el repositorio** (`estado/`), una tabla por archivo de texto. Cada commit del bot
  muestra exactamente qué cambió, y cualquier versión anterior se puede recuperar desde git.
- **Las respuestas de las APIs** no se suben (son de terceros): se guardan en la caché de GitHub Actions.
- **Temporada 1.** Los boletos de la primera versión (con cuotas y bankroll virtual) se conservan, solo
  para consulta, en la pantalla *Archivo*.

## Cómo se mide si funciona

Cada pronóstico se compara con **la frecuencia de la liga**: cuántas veces pasa lo mismo en esa liga esta
temporada. Por ejemplo, si en la Premier el 55 % de los partidos tiene más de 9.5 córners y el modelo dice
78 % para un partido concreto, ese pronóstico tiene un *lift* de +23 puntos.

- **Acierto real frente a la liga**: si los pronósticos aciertan más que la frecuencia de la liga, la
  estadística sabe algo más que "lo de siempre".
- **Calibración**: lo que el modelo dice 70 % debería cumplirse más o menos 7 de cada 10 veces.
- **Brier** (error de las probabilidades) y su mejora frente a usar siempre la frecuencia de la liga.
- **Variantes en sombra** (`config/variantes.json`): otras configuraciones de filtros evaluadas sobre los
  mismos pronósticos guardados, sin cambiar nada. Sirven para decidir ajustes con datos.
- **Tickets por estrategia**: cuántos se aciertan frente a la probabilidad que anunciaban.

Con menos de 200 pronósticos resueltos los números todavía dependen mucho de la suerte.

## Puesta en marcha en GitHub

1. **Secretos** (Settings → Secrets and variables → Actions → *New repository secret*):
   - `FOOTBALL_DATA_KEY`: clave gratuita de https://www.football-data.org/client/register
   - Las estadísticas de football-data.co.uk no necesitan clave.
2. **Variable** opcional (misma pantalla, pestaña *Variables*): `ZONA_HORARIA_UTC` (por defecto −5, Perú).
3. **Settings → Pages → Source: GitHub Actions.**
4. **Actions → Actualizar laboratorio → Run workflow** para la primera ejecución.
5. La web queda en `https://<usuario>.github.io/<repo>/`.

> El repositorio debe ser **público** para tener Pages gratis: cualquiera puede ver el historial y los
> filtros. Las claves nunca se ven (son secretos).
>
> GitHub desactiva los cron de repositorios sin actividad durante 60 días. Los commits del bot mantienen el
> repositorio activo, pero si un día la web deja de actualizarse, revisa la pestaña Actions.

## Acciones manuales

Se hacen desde **Actions → Actualizar laboratorio → Run workflow**, eligiendo la acción. La web muestra en
cada pantalla qué acción y qué número usar.

| Acción | id | valor | motivo |
|---|---|---|---|
| `ciclo` (actualizar ahora) | | | |
| `marcador`: resultado que la API no trae | número del partido | `2-1` | |
| `anular`: un ticket con error (sale de las estadísticas, sigue visible) | número del ticket | | por qué |

Si la acción no se puede hacer, la ejecución termina en rojo con el motivo y el historial no cambia.

## Qué cubren las fuentes gratuitas

| Dato | Fuente | Limitación |
|---|---|---|
| Partidos y resultados de LaLiga, Premier, Serie A, Bundesliga, Ligue 1, Champions, Primeira Liga y Eredivisie | football-data.org | 10 consultas por minuto |
| Córners, faltas, tarjetas y tiros | football-data.co.uk (CSV) | se publican 1 a 3 días después del partido; no hay de la Champions |
| Alineaciones | Ninguna | Siempre figuran como pendientes |
| Liga 1 de Perú | Ninguna con la temporada actual | Queda en pausa hasta tener otra fuente |

En la Champions solo se pronostican resultado, goles y ambos marcan. Los pronósticos de córners, faltas,
etc. se resuelven cuando llegan las estadísticas; si no llegan en 10 días quedan "nulos" y no cuentan.

## Filtros (config/filtros.json)

| Capa | Qué revisa | Ajustes principales |
|---|---|---|
| 1 · Partido | Liga en rojo y datos suficientes de los dos equipos (goles y estadísticas) | `min_partidos_equipo`, `min_partidos_estadisticas` |
| 2 · Modelo | Probabilidad mínima, no casi segura, y lift sobre la liga | `prob_min`, `prob_max`, `lift_min` |
| 3 · Confirmación | Los últimos partidos de cada equipo cumplen el pronóstico (goles, ambos marcan, ganador, córners, faltas...) | sección `capa3` |
| 4 · Puntuación | 45 % probabilidad + 35 % lift + 20 % confianza (liga, datos, alineación) | `puntuacion_min` |
| 5 · Principales | Como mucho 2 por partido, de mercados distintos | `max_por_partido` |

El empate nunca se recomienda. Se guardan todos los pronósticos con probabilidad desde el 55 % (pasen o no),
para poder evaluar las variantes en sombra y ver si un mercado descartado predice bien.

### Tickets (config/tickets.json)

Combinaciones sin dinero, una por estrategia y día, armadas antes de los partidos: *Seguro*, *Solo goles*,
*Solo resultado*, *Córners y tiros*, *Faltas y tarjetas* y *Lo que nadie imagina* (las de más lift). Cada
jugada debe tener al menos 80 % y el ticket al menos 65 % de probabilidad conjunta, con jugadas de partidos
distintos y como mucho 4.

Cada cambio en `filtros.json`, `tickets.json` o `variantes.json` crea una **versión nueva de filtros**, y
cada pronóstico y ticket guarda la suya. Cambia los umbrales como mucho una vez al mes y anota el motivo en
`docs/bitacora_pruebas.md`.

### Competiciones (config/competiciones.json)
Para activar o desactivar una, cambia `"activa"` y haz commit: la siguiente actualización ya lo aplica.
`"uk"` es el código del CSV de football-data.co.uk de esa liga (sin él no hay córners, faltas, etc.).

## Prueba con temporadas pasadas (backtest)

```bash
uv run python scripts/backtest.py --descargar   # una sola vez: CSV de football-data.co.uk en datos/historicos
uv run python scripts/backtest.py               # con los filtros actuales
uv run python scripts/backtest.py --variantes   # compara las variantes de config/variantes.json
```

Cada partido se analiza solo con los partidos anteriores de su temporada, con los mismos modelos y filtros
que la web. Mide el acierto frente a la frecuencia de la liga, el Brier y la calibración por mercado.

## En tu computadora

Con [uv](https://docs.astral.sh/uv/):

```bash
uv sync
uv run pytest                              # tests (no necesitan internet)
uv run python -m backend.ejecutar          # un ciclo en modo demo (datos inventados, sin claves)
python -m http.server -d web 8000          # abre http://localhost:8000
```

El modo demo guarda en `datos/estado_demo/` y nunca toca el historial real. Para usar datos reales en local,
copia `.env.example` como `.env` y pon tus claves con `MODO=real`: entonces escribe en `estado/`, así que
haz `git pull` antes y no lo subas mientras Actions esté corriendo.

## Estructura

```
backend/
  ejecutar.py        punto de entrada (ciclo y acciones manuales)
  persistencia.py    estado/*.jsonl ⇄ base de datos de trabajo
  exportar.py        web/data/*.json
  fuentes/           football-data.org, football-data.co.uk, API-Football y la fuente demo
  motor/             modelo de goles, modelo de conteo, frecuencias de liga, filtros, puntuación, mercados
  servicios/         recolector, estadísticas, análisis, tickets, resultados, métricas, panel, consultas, ciclo
config/              competiciones, filtros, tickets y variantes en sombra
estado/              historial permanente (lo escribe el bot)
web/                 la web estática (index.html, app.js, estilos.css)
scripts/             backtest y verificación de cobertura
tests/               motor, backtest, persistencia y un ciclo completo en modo demo
docs/                bitácora de pruebas
```

## Pendiente

- Fase 2: corrección automática de la calibración por mercado cuando haya muestra suficiente.
- Efecto de las bajas de jugadores y rotaciones.
- Estadísticas para la Champions y la Liga 1 (no hay fuente gratuita).
- Semáforo de confianza por liga calculado automáticamente con el historial.

## Licencia

MIT. Ver [LICENSE](LICENSE).
