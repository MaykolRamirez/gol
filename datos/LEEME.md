# datos/

Archivos de trabajo que **no se suben** al repositorio:

- `laboratorio.db`: base de datos temporal. Se reconstruye desde `estado/` en cada ejecución.
- `cache_api.jsonl`: respuestas guardadas de las APIs. En GitHub se conserva con la caché de Actions.
- `estado_demo/`, `laboratorio_demo.db`, `demo_estado.json`: el modo demo, separado del historial real.
- `historicos/` y `backtest/`: CSV de football-data.co.uk para el backtest (`scripts/backtest.py`).

El historial real (boletos, bankroll, selecciones, cuotas) está en `estado/`.
