# Laboratorio de Pronósticos

Analiza partidos de fútbol con datos reales, filtra solo las apuestas con ventaja, las **simula** con un
bankroll virtual y guarda todo en un historial para medir con datos si el sistema funciona antes de
arriesgar dinero real.

Funciona **sin servidor y sin tu computadora encendida**: GitHub Actions descarga los datos, analiza y
apuesta cada hora, y la web se publica en GitHub Pages.

> Ningún modelo garantiza ganancias. El bankroll es **virtual**: es un experimento para medir si existe una ventaja real.

## Cómo funciona

```
GitHub Actions (cada hora, y cuando quieras desde la pestaña Actions)
 cargar      estado/*.jsonl → base de datos de trabajo (SQLite temporal)
 partidos    football-data.org: calendario y resultados de la temporada actual
 boletos     bloquea los que empezaron (cuota de cierre) y liquida los terminados
 cuotas      The Odds API: resultado y goles de varias casas (con cupo diario)
 análisis    modelo de Poisson + 5 capas de filtros, partidos de las próximas 24 horas
 apuestas    lo que pasa los filtros se apuesta solo (reglas de bankroll de siempre)
 exportar    web/data/*.json → GitHub Pages
 guardar     base de datos → estado/*.jsonl → commit del bot
```

- **El historial vive en el repositorio** (`estado/`), una tabla por archivo de texto. Cada commit del bot
  muestra exactamente qué cambió, y cualquier versión anterior se puede recuperar desde git.
- **Boletos automáticos.** Sustituyen al botón "Apostar". Se aplican las mismas reglas de dinero (Kelly,
  tope diario, máximo de boletos, pausas y bloqueos). Si una regla lo impide, la web lo indica en la jugada.
  Se desactivan con `"boletos_automaticos": false` en `config/bankroll.json`.
- **Las respuestas de las APIs** no se suben (son de terceros): se guardan en la caché de GitHub Actions.

## Puesta en marcha en GitHub

1. **Secretos** (Settings → Secrets and variables → Actions → *New repository secret*):
   - `FOOTBALL_DATA_KEY`: clave gratuita de https://www.football-data.org/client/register
   - `ODDS_API_KEY`: clave gratuita de https://the-odds-api.com (opcional, pero sin ella no hay cuotas)
2. **Variables** opcionales (misma pantalla, pestaña *Variables*): `ODDS_API_DIA_RENOVACION` (día del mes en
   que se renuevan tus créditos, por defecto 1) y `ZONA_HORARIA_UTC` (por defecto −5, Perú).
3. **Settings → Pages → Source: GitHub Actions.**
4. **Actions → Actualizar laboratorio → Run workflow** para la primera ejecución.
5. La web queda en `https://<usuario>.github.io/<repo>/`.

> El repositorio debe ser **público** para tener Pages gratis: cualquiera puede ver el historial de boletos
> virtuales y los filtros. Las claves nunca se ven (son secretos).
>
> GitHub desactiva los cron de repositorios sin actividad durante 60 días. Los commits del bot mantienen el
> repositorio activo, pero si un día la web deja de actualizarse, revisa la pestaña Actions.

## Acciones manuales

Lo que antes eran botones se hace desde **Actions → Actualizar laboratorio → Run workflow**, eligiendo la
acción. La web muestra en cada pantalla qué acción y qué número usar.

| Acción | id | valor | motivo |
|---|---|---|---|
| `ciclo` (actualizar ahora) | | | |
| `cuota`: cuota de tu casa para una selección sin cuota | número de la selección | `1.95` | |
| `marcador`: resultado que la API no trae | número del partido | `2-1` | |
| `anular`: un boleto con error (sale de las estadísticas, sigue visible) | número del boleto | | por qué |
| `temporada`: archiva la temporada y reinicia el bankroll | | nombre, p. ej. `Temporada 2` | |

Si la acción no se puede hacer (por ejemplo, el partido ya empezó), la ejecución termina en rojo con el
motivo y el historial no cambia.

## Qué cubren las fuentes gratuitas

| Dato | Fuente | Limitación |
|---|---|---|
| Partidos y resultados de LaLiga, Premier, Serie A, Bundesliga, Ligue 1, Champions, Primeira Liga y Eredivisie | football-data.org | 10 consultas por minuto |
| Cuotas de resultado y goles | The Odds API | unos 500 créditos al mes (2 por consulta), repartidos solos: cupo diario según créditos y días que faltan |
| Cuotas de empate no apuesta y ambos marcan | Ninguna | Aparecen en "Candidatas sin cuota": usa la acción `cuota` |
| Alineaciones | Ninguna | Siempre figuran como pendientes |
| Liga 1 de Perú | Ninguna con la temporada actual | Queda en pausa hasta tener otra fuente |

Con API-Football de pago (que cubre también la Liga 1) pon el secreto `API_FOOTBALL_KEY` y la variable
`FUENTE_PARTIDOS=api_football`.

## Reglas y filtros

### Dinero (config/bankroll.json)
Bankroll virtual de 1.000 $, stake con 1/4 de Kelly, máximo 2 % por simple y 1 % por doble, tope diario del
5 %, máximo 3 boletos al día, pausa de 24 h tras 3 boletos perdidos seguidos, bloqueo con pérdida semanal
del 15 % y stakes a la mitad si el bankroll cae un 20 % desde su máximo.

### Filtros (config/filtros.json)
| Capa | Qué revisa | Ajustes principales |
|---|---|---|
| 1 · Partido | Liga en rojo, datos suficientes, partido trampa (cuota del favorito que cae mucho) | `min_partidos_equipo`, `caida_cuota_trampa` |
| 2 · Modelo | Probabilidad, rango de cuota, casas, ventaja, ventaja sospechosa, acuerdo con el mercado, estabilidad | `prob_min`, `ventaja_min`, `ventaja_max_valida`, `cuota_min`, `cuota_max`, `min_casas` |
| 3 · Mercado | Goles esperados y frecuencias recientes (goles, ambos marcan), diferencia de goles esperados (resultado) | sección `capa3` |
| 4 · Puntuación | 40 % probabilidad + 35 % ventaja + 25 % confianza (liga, datos, alineación) | `puntuacion_min` |
| 5 · Cartera | Una selección por partido, dobles solo con combinables de partidos distintos | sección `combinables` |

Cada cambio en `filtros.json` o `bankroll.json` crea una **versión nueva de filtros**, y cada boleto guarda
la suya. Cambia los umbrales como mucho una vez por semana y anota el motivo en `docs/bitacora_pruebas.md`.

### Competiciones (config/competiciones.json)
Para activar o desactivar una, cambia `"activa"` y haz commit: la siguiente actualización ya lo aplica.

## Prueba con temporadas pasadas (backtest)

```bash
uv run python scripts/backtest.py --descargar   # una sola vez: CSV de football-data.co.uk en datos/historicos
uv run python scripts/backtest.py               # con los filtros actuales
uv run python scripts/backtest.py --variantes   # compara configuraciones
```

Cada partido se analiza solo con los partidos anteriores, con el mismo modelo y los mismos filtros que la web.
Resultado del 24/11/2026 (7 ligas, temporadas 2022-23 a 2025-26, filtros v1.0):

| Escenario | Apuestas | Acierto | ROI | CLV | Bankroll |
|---|---|---|---|---|---|
| Mejor cuota entre varias casas | 377 | 62 % | +6,7 % | +0,4 % | +38 % |
| Solo una casa (Bet365) | 332 | 59 % | +0,1 % | −1,8 % | −17,5 % |

La ventaja depende de comparar cuotas entre varias casas. Apostando siempre en una sola casa, desaparece.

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
  fuentes/           football-data.org, API-Football, The Odds API y la fuente demo
  motor/             modelo de goles, fuerzas, filtros, puntuación, stake, mercados
  servicios/         recolector, análisis, boletos, automático, panel, métricas, consultas, ciclo
config/              competiciones, filtros y bankroll
estado/              historial permanente (lo escribe el bot)
web/                 la web estática (index.html, app.js, estilos.css)
scripts/             backtest y verificación de cobertura de las APIs
tests/               motor, backtest, persistencia y un ciclo completo en modo demo
docs/                bitácora de pruebas
```

## Pendiente

- Efecto de las bajas de jugadores y rotaciones.
- Ajuste por altura y viajes en Liga 1 y Libertadores.
- Ranking tipo Elo para torneos de selecciones (tienen pocos partidos).
- Córners, tarjetas y hándicap asiático.
- Semáforo de confianza por liga calculado automáticamente con el historial.

## Licencia

MIT. Ver [LICENSE](LICENSE).
