# Admin Analytics — ETL (Firestore → PostgreSQL)

Este servicio contiene **solo el ETL**: lee los datos de Firestore y los carga
(upsert) en PostgreSQL. Al terminar invalida la caché de Redis
(`admin:analytics:*`).

> La API que expone los reportes vive en **otro repositorio**; acá no hay código de API.

## 0. Requisitos previos

- Python 3.11+
- Docker + Docker Compose (para Postgres y Redis)
- Cuenta de servicio de Firebase (`firebaseAccount.json`)

## 1. Entorno virtual y dependencias

```bash
cd Analitycs/service
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 2. Variables de entorno

Creá el `.env` **dentro de `service/`**:

```bash
cp ../.env.example .env
```

```bash
# PostgreSQL
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=anti_procrastinacion
POSTGRES_USER=analytics_user
POSTGRES_PASSWORD=changeme

# Redis (el ETL solo lo usa para invalidar la caché; si no está, sigue igual)
REDIS_HOST=localhost
REDIS_PORT=6379
REDIS_DB=0

# Firebase
FIREBASE_CREDENTIALS_PATH=./firebaseAccount.json
```

> ⚠️ Nunca commitear el `.env` ni `firebaseAccount.json` (están en `.gitignore`).

## 3. Levantar PostgreSQL y Redis

```bash
cd ..
docker compose up -d
docker compose ps   # esperar "healthy"
cd service
```

El esquema (`tablaGeneralAdmin.sql` + `cache.sql`) se aplica solo al crear el contenedor.

## 4. Correr el ETL

```bash
python -m app.etl.etl_firestore_to_postgres
```

Imprime un resumen de filas cargadas/descartadas por tabla.

Para verificar solo la conexión a Firebase:

```bash
python check_firebase_connection.py
```

## 5. Programación (cron)

El ETL se ejecuta **una vez cada 12 horas** con `run_etl.sh`:

```
0 */12 * * * /ruta/a/Analitycs/service/run_etl.sh
```

## 6. Tests

```bash
pytest
```

## Problemas comunes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `pydantic_settings` no encuentra variables | `.env` no está en `service/` | Correr desde `service/` |
| Error de conexión a Postgres | Contenedor no levantado | `docker compose ps` y esperar `healthy` |
| `firebase_admin.exceptions...` | Falta `firebaseAccount.json` o ruta mal | Revisar `FIREBASE_CREDENTIALS_PATH` |
| Puerto 5432/6379 ocupado | Otro servicio local | Cambiar `POSTGRES_PORT`/`REDIS_PORT` en `.env` y `docker-compose.yml` |

## Apagar

```bash
cd Analitycs
docker compose down      # mantiene los datos
docker compose down -v   # borra todos los datos
```
