# Resumen — carpeta `Analitycs` (ETL + base de datos analítica)

> Documento pensado para pasar contexto completo del proyecto. Complementa a `APIAdmin/Resumen.md`.

## 1. Contexto general del proyecto

Proyecto **"Anti-Procrastinación"**: una app móvil cuyos datos viven en **Firebase Firestore** (usuarios, actividad, uso de apps, tareas, grupos y desafíos). Se construyó un **panel de administración con analíticas** compuesto por tres piezas independientes:

| Pieza | Carpeta | Rol |
|---|---|---|
| **ETL + BD analítica** | `Analitycs/` (este documento) | Copia/transforma datos de Firestore a PostgreSQL y mantiene la caché Redis consistente |
| **API de administración** | `APIAdmin/` | API FastAPI que expone las analíticas y la gestión de admins |
| **Front del admin** | `FrontAdmin/` | Repo aparte (`TpFinal-Procastinacion/FrontAdmin`); solo tiene `config.js` iniciado |

Flujo de datos:

```
Firestore ──(ETL cada 12 h)──► PostgreSQL ──► APIAdmin (FastAPI + Redis) ──► FrontAdmin
                         └──► invalida claves Redis "admin:analytics:*"
```

## 2. Qué es `Analitycs`

Repositorio **solo ETL** (no contiene API; esta se eliminó de aquí y vive en `APIAdmin/`). Responsabilidades:

1. Levantar la infraestructura de persistencia (PostgreSQL 16 + Redis 7) con Docker Compose.
2. Definir el esquema de datos analítico (tablas de hechos y dimensiones).
3. Ejecutar el ETL Firestore → PostgreSQL.
4. Invalidar la caché Redis tras cada corrida.
5. Proveer un CLI para crear el **SUPERADMIN** del panel.

## 3. Estructura

```
Analitycs/
├── docker-compose.yml          # postgres (analytics_postgres:5432) y redis (analytics_redis:6379)
├── tablaGeneralAdmin.sql       # esquema completo (se monta como 1_schema.sql en el init de Postgres)
├── Cache.sql / cache.sql       # índices (montado como 2_indexes.sql)
├── Analyticas del admin.txt    # listado de analíticas requeridas
├── .env.example                # plantilla de variables
├── .gitignore                  # ignora .env, firebaseAccount*.json, logs, run_etl.sh, .venv
├── .specify/ y .github/skills/ # artefactos de Spec Kit (metodología de specs; constitution.md)
└── service/
    ├── .env                    # variables reales (no se commitea)
    ├── firebaseAccount.json    # credencial de servicio Firebase (no se commitea)
    ├── requirements.txt
    ├── run_etl.sh              # script que ejecuta el ETL desde cron (ignorado por git)
    ├── check_firebase_connection.py  # prueba rápida de conexión a Firestore
    ├── logs/etl.log            # salida del cron
    ├── pytest.ini
    ├── README.md               # guía ETL
    ├── app/
    │   ├── config.py           # Settings (pydantic-settings) desde .env
    │   ├── db/postgres.py      # pool psycopg3
    │   ├── db/redis_client.py  # cliente Redis
    │   ├── cache/analytics_cache.py  # helpers de caché (invalidate_pattern)
    │   ├── etl/etl_firestore_to_postgres.py  # ETL principal
    │   ├── etl/transformers.py # funciones puras de transformación (testeadas)
    │   └── cli/create_superadmin.py  # CLI para crear el SUPERADMIN
    └── tests/test_transformers.py    # 18 tests pytest (pasan)
```

## 4. Base de datos (`tablaGeneralAdmin.sql`)

PostgreSQL, BD `anti_procrastinacion`, usuario `analytics_user`.

| Tabla | Contenido |
|---|---|
| `dim_users` | Dimensión de usuarios (id Firestore, datos demográficos: género, país, edad/fecha nac., dispositivo, fecha de registro, etc.). Columna `rol` (default `'User'`). |
| `admin_users` | Administradores del panel: `admin_id`, `username` (único), `email`, `password_hash` (bcrypt), `rol` (`CHECK` en `'SUPERADMIN'`/`'Admin'`), `is_active`, `created_by` (FK a `admin_users`, `ON DELETE SET NULL`), `created_at`. |
| `fact_user_activity` | Actividad / tiempo de pantalla por usuario. |
| `fact_app_usage` | Uso por aplicación. |
| `fact_challenges` | Desafíos de grupos. |
| `fact_tasks` | Tareas de usuarios (con estado). |
| `fact_user_groups` | Pertenencia usuario–grupo. |

- Índice único parcial `uq_single_superadmin`: **solo puede existir un SUPERADMIN**.
- Los scripts SQL se ejecutan automáticamente solo al **crear el volumen** de Postgres. En una BD ya existente hay que aplicarlos a mano (`psql`/`docker exec`).

## 5. ETL (`etl_firestore_to_postgres.py`)

- Lee de Firestore: `users`, `users/{id}/activity`, `users/{id}/appUsage`, `users/{id}/tasks`, `groups/{id}/challenges`, `groups/{id}/members`.
- Transforma con `transformers.py` y hace **upsert** en Postgres (idempotente). El upsert de usuarios fija `rol='User'` (nunca pisa admins, que están en otra tabla).
- `transform_challenge` descarta intencionalmente los desafíos que no cumplen las reglas (en la prueba: 1 desafío omitido).
- Al terminar, **invalida en Redis** las claves `admin:analytics:*` para que la API no sirva datos viejos.
- Resultado de la última prueba real: users 3, activity 1, app_usage 1, challenges 0 (1 omitido), tasks 1, user_groups 3.

### Programación
- **Cada 12 horas** (antes era nocturno; se cambió en docs y código). Cron instalado: `0 */12 * * *` ejecutando `service/run_etl.sh`, que hace `cd` a `service`, usa `.venv/bin/python -m app.etl.etl_firestore_to_postgres` y redirige a `logs/etl.log`.

## 6. CLI SUPERADMIN

`python -m app.cli.create_superadmin` (desde `Analitycs/service`, con la venv activa):
- Pide usuario, email y contraseña (con `getpass`; opcionalmente toma `SUPERADMIN_PASSWORD` del entorno).
- Guarda el hash **bcrypt** en `admin_users` con `rol='SUPERADMIN'`.
- Falla si ya existe un SUPERADMIN (por el índice único). Para resetear: borrar esa fila y volver a correr el CLI.
- Los demás admins (rol `Admin`) los crea el SUPERADMIN desde la API.

## 7. Variables de entorno (`service/.env`)

`POSTGRES_HOST/PORT/DB/USER/PASSWORD`, `REDIS_HOST/PORT/DB`, `CACHE_TTL_DEFAULT`, `CACHE_TTL_REALTIME`, `CACHE_TTL_SLOW`, `FIREBASE_CREDENTIALS_PATH` (`./firebaseAccount.json`).

## 8. Cómo ejecutarlo

```bash
cd Analitycs
docker compose up -d                       # Postgres + Redis
cd service
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python check_firebase_connection.py        # verifica Firestore
python -m app.etl.etl_firestore_to_postgres  # corrida manual del ETL
python -m app.cli.create_superadmin        # crear SUPERADMIN
pytest                                     # tests de transformers
```

## 9. Dependencias

`psycopg[binary]`, `psycopg-pool`, `redis`, `pydantic-settings`, `firebase-admin`, `python-dotenv`, `bcrypt`, `pytest`, `pytest-cov`.

## 10. Notas, decisiones y pendientes

- Decisión: **separar** ETL (aquí) de API (`APIAdmin/`); ambos comparten la misma BD y Redis.
- Hay código ETL duplicado también dentro de `APIAdmin/FastApi/service/app/etl/` (versión anterior); la referencia vigente es la de esta carpeta.
- `APIAdmin/FastApi/postgre.sql` **no** incluye `admin_users`; la fuente correcta del esquema es `Analitycs/tablaGeneralAdmin.sql`.
- Secretos (`.env`, `firebaseAccount.json`) están en `.gitignore`: nunca commitearlos.
- La BD local contiene datos de prueba (por ejemplo un admin `sele`).
