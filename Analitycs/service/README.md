# Admin Analytics Service — Guía de puesta en marcha

API en **FastAPI** que expone reportes de solo lectura para el Panel Admin.
Consume **PostgreSQL** (poblado por un ETL desde Firestore) con una capa de
caché **Redis** (read-through) delante.

> Para entender la arquitectura general (Firestore → ETL → PostgreSQL → Redis
> → API → Panel Admin), ver el `README.md` en la raíz de `Analitycs/`.
> Esta guía es solo el paso a paso para **levantar el servicio en tu máquina**.

## 0. Requisitos previos

- Python 3.11+ (recomendado)
- Docker + Docker Compose (para Postgres y Redis)
- Una cuenta de servicio de Firebase (`firebase-service-account.json`), **solo
  necesaria si vas a correr el ETL**; para levantar la API sola no hace falta.

## 1. Clonar y ubicarte en la carpeta del servicio

```bash
cd Analitycs/service
```

Todo lo que sigue asume que estás parado en `Analitycs/service/`.

## 2. Crear y activar el entorno virtual

```bash
python3 -m venv .venv
source .venv/bin/activate      # Linux / macOS
# .venv\Scripts\activate       # Windows (PowerShell)
```

## 3. Instalar dependencias

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## 4. Configurar variables de entorno

Creá el archivo `.env` **dentro de `service/`** (no en la raíz de `Analitycs/`,
porque `Settings` lo busca en el directorio de trabajo actual):

```bash
cp ../.env.example .env
```

Y revisá/ajustá los valores según tu entorno:

```bash
# PostgreSQL
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=anti_procrastinacion
POSTGRES_USER=analytics_user
POSTGRES_PASSWORD=changeme

# Redis
REDIS_HOST=localhost
REDIS_PORT=6379
REDIS_DB=0

# TTLs de cache (segundos)
CACHE_TTL_DEFAULT=600
CACHE_TTL_REALTIME=300
CACHE_TTL_SLOW=900

# Firebase (solo necesario para correr el ETL)
FIREBASE_CREDENTIALS_PATH=./firebase-service-account.json
```

> ⚠️ Nunca commitear el `.env` ni `firebase-service-account.json` — ya están
> excluidos por `.gitignore`.

## 5. Levantar PostgreSQL y Redis con Docker

Desde `Analitycs/` (un nivel arriba, donde está el `docker-compose.yml`):

```bash
cd ..
docker compose up -d
docker compose ps   # verificar que postgres y redis estén "healthy"
cd service
```

Esto crea:
- `analytics_postgres` en el puerto `5432`, con el esquema (`postgre.sql` +
  `indexes.sql`) ya aplicado automáticamente al iniciar el contenedor.
- `analytics_redis` en el puerto `6379`.

## 6. (Opcional) Cargar datos desde Firestore

Si querés que la API tenga datos reales para responder, corré el ETL antes de
levantar el servidor. Necesitás el archivo `firebase-service-account.json` en
`service/` (ver sección Firebase más abajo).

```bash
python -m app.etl.etl_firestore_to_postgres
```

Al finalizar, imprime un resumen de filas cargadas/descartadas por colección
e invalida automáticamente la caché de Redis.

### Verificar la conexión a Firebase antes de correr el ETL completo

```bash
python check_firebase_connection.py
```

Este script solo valida que la credencial funcione y que las colecciones
esperadas (`users`, `user_activity`, `app_usage`, `challenges_progress`,
`tasks_sync`, `group_memberships`) sean accesibles, sin escribir nada en
PostgreSQL.

## 7. Levantar la API

```bash
uvicorn app.main:app --reload --port 8000
```

- Documentación interactiva (Swagger): http://localhost:8000/docs
- Health check: http://localhost:8000/health
- Endpoints de reportes: `http://localhost:8000/api/admin/analytics/...`
  (ver `app/routers/analytics_router.py` para el listado completo)

## 8. Correr los tests

```bash
pytest
```

(`pytest.ini` ya apunta a `tests/` con `pythonpath = .`, no requiere flags
extra).

## Resumen de comandos (todo junto)

```bash
cd Analitycs/service
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env
cd .. && docker compose up -d && cd service
# (opcional) coloca firebase-service-account.json en esta carpeta
python check_firebase_connection.py   # opcional, si vas a correr el ETL
python -m app.etl.etl_firestore_to_postgres   # opcional
uvicorn app.main:app --reload --port 8000
```

## Problemas comunes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `pydantic_settings` no encuentra variables | `.env` no está en `service/` o falta activar el venv | Verificá que el `.env` esté junto a `app/` y que estés parado en `service/` al correr `uvicorn`/`pytest` |
| Error de conexión a Postgres/Redis | Contenedores no levantados o healthcheck en curso | `docker compose ps` y esperar a que digan `healthy` |
| `firebase_admin.exceptions...` al correr el ETL | Falta `firebase-service-account.json` o la ruta en `.env` está mal | Verificar `FIREBASE_CREDENTIALS_PATH` y que el archivo exista en esa ruta |
| Puerto 5432/6379 ocupado | Otro servicio local usando esos puertos | Cambiar `POSTGRES_PORT`/`REDIS_PORT` en `.env` y en `docker-compose.yml` |

## Levantar todo (comandos exactos)

Suponiendo que ya hiciste el setup inicial (venv creado, dependencias
instaladas, `.env` configurado — pasos 2 a 4), para prender todo de nuevo en
una sesión nueva:

```bash
# 1. Levantar PostgreSQL + Redis (contenedores Docker)
cd Analitycs
docker compose up -d
docker compose ps        # esperar a que ambos digan "healthy"

# 2. Levantar la API (FastAPI/uvicorn)
cd service
source .venv/bin/activate
uvicorn app.main:app --reload --port 8000
```

- Con `--reload`, la terminal queda "colgada" mostrando logs en vivo; `Ctrl+C`
  para frenar solo la API (Postgres/Redis en Docker siguen corriendo).
- Para dejarla corriendo en background sin bloquear la terminal:
  ```bash
  nohup uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/uvicorn.log 2>&1 &
  ```
  (el PID te lo devuelve el propio shell; podés verlo después con
  `ps aux | grep uvicorn`, y los logs con `tail -f /tmp/uvicorn.log`).

- Verificar que todo responde:
  ```bash
  curl http://localhost:8000/health
  ```

## Apagar todo (comandos exactos)

```bash
# 1. Parar la API
#    - Si la corriste en primer plano: Ctrl+C en esa terminal.
#    - Si la corriste en background con nohup:
pkill -f "uvicorn app.main:app"

# 2. Parar PostgreSQL + Redis (mantiene los datos cargados)
cd Analitycs
docker compose down

# 2-bis. Si además querés BORRAR todos los datos (Postgres y Redis desde cero)
docker compose down -v
```

