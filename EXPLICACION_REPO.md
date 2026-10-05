# El repo completo, explicado

## 1. Qué es

Es el **backend de analíticas del Panel de Administración** de una app "anti-procrastinación" (una app móvil que mide el tiempo en pantalla, las tareas, los desafíos y los grupos). Hace tres cosas:

1. **Copia los datos** de la app, que viven en Firebase/Firestore, a una base PostgreSQL. Eso lo hace el **ETL**.
2. **Calcula métricas** con SQL sobre PostgreSQL. Por ejemplo: total de usuarios, usuarios activos o el top 5 de apps.
3. **Expone esas métricas** en una API REST con **FastAPI**. Delante de PostgreSQL hay un **caché Redis** para que las respuestas sean rápidas.

El Panel Admin (hecho en React) **solo habla con esta API**. Nunca consulta Firestore ni PostgreSQL directamente.

```mermaid
flowchart TD
    A[Firestore - datos de la app movil] -->|ETL cada 12 horas, upsert| B[(PostgreSQL)]
    B --> C{Redis cache}
    C -->|HIT| E[FastAPI /api/admin/analytics]
    C -->|MISS: consulta Postgres y guarda con TTL| B
    E --> F[Panel Admin React]
    A -. al terminar el ETL invalida .-> C
```

**Stack:** Python, FastAPI, psycopg 3 (con pool de conexiones), Redis, Pydantic, firebase-admin, pytest y Docker Compose.

---

## 2. Archivos de la raíz y de `Analitycs/`

| Archivo | Qué es |
|---|---|
| [README.md](README.md) | Documentación general: arquitectura, claves de Redis, ejemplos de JSON y decisiones tomadas. |
| [Analitycs/Analyticas del admin.txt](Analitycs/Analyticas%20del%20admin.txt) | **El requerimiento original**: las 13 métricas que pidió el admin. Todo el proyecto sale de acá. |
| [Analitycs/tablaGeneralAdmin.sql](Analitycs/tablaGeneralAdmin.sql) | El esquema de PostgreSQL (el `CREATE TABLE` de las 6 tablas). |
| [Analitycs/cache.sql](Analitycs/cache.sql) | **Solo contiene índices** de PostgreSQL. A pesar del nombre, no tiene nada que ver con Redis. |
| [Analitycs/docker-compose.yml](Analitycs/docker-compose.yml) | Levanta PostgreSQL 16 y Redis 7. En el primer arranque, ejecuta automáticamente los dos `.sql` (vía `docker-entrypoint-initdb.d`). |
| [Analitycs/specs/001-reportes-fastapi/spec.md](Analitycs/specs/001-reportes-fastapi/spec.md) | La especificación formal de la API: requisitos numerados como FR-xxx, historias de usuario y "discrepancias conocidas" entre la spec y el código. |
| [Analitycs/specs/002-swagger-docs/spec.md](Analitycs/specs/002-swagger-docs/spec.md) | La especificación para poder probar todos los endpoints desde Swagger (`/docs`), incluido un login de prueba. |
| `specs/*/checklists/requirements.md` | Checklists de calidad de cada spec. |

---

## 3. El modelo de datos (PostgreSQL)

Es un **modelo estrella**, típico de analítica: una tabla **dimensión** (`dim_`) con el perfil del usuario y varias tablas de **hechos** (`fact_`) con los eventos.

| Tabla | Guarda | Clave única (para que no haya duplicados) |
|---|---|---|
| `dim_users` | El perfil de cada usuario: género, edad, país, dispositivo, fecha de registro y de último login | `user_id` (el mismo UID de Firebase) |
| `fact_user_activity` | Una fila por cada usuario y día en que usó la app | `(user_id, activity_date)` |
| `fact_app_usage` | Los minutos de uso por usuario, día y app | `(user_id, usage_date, package_name)` |
| `fact_challenges` | Los desafíos de cada usuario | `(user_id, challenge_id)` |
| `fact_tasks` | Las tareas de cada usuario | `(user_id, task_id)` |
| `fact_user_groups` | Las membresías a grupos | `(user_id, group_id, joined_at)`. Incluye `joined_at` para conservar el historial si alguien sale de un grupo y vuelve a entrar. |

Todas las tablas `fact_*` tienen una **clave foránea (FK)** hacia `dim_users(user_id)`.

**Convenciones que conviene saber:**

- Los timestamps se guardan como **epoch en milisegundos (`BIGINT`)**.
- Las fechas de calendario se guardan como `TEXT 'YYYY-MM-DD'`. Esto sigue lo que dice la "constitution" del proyecto.
- `gender`, `country` y `device` son `VARCHAR` libres, no ENUM. Así no se fijan de antemano los valores posibles.
- No se guardan `email` ni `display_name` en PostgreSQL. La razón es **minimizar los datos personales**: ningún reporte los necesita.

---

## 4. El servicio Python (`Analitycs/service/app/`)

Está organizado en **capas: Controller → Service → Repository**.

### [config.py](Analitycs/service/app/config.py)

Define la clase `Settings` (con pydantic-settings), que lee variables de entorno o un archivo `.env`: credenciales de PostgreSQL y Redis, la ruta a las credenciales de Firebase y los **TTL del caché**:

- `realtime` = 5 min, para usuarios activos.
- `default` = 10 min, para la mayoría de las métricas.
- `slow` = 15 min, para género, país y dispositivos, que cambian poco.

### [main.py](Analitycs/service/app/main.py)

Crea la app FastAPI, registra el router y expone `/health`. Swagger queda disponible automáticamente en `/docs`.

### `db/`

- **[postgres.py](Analitycs/service/app/db/postgres.py)**: un `ConnectionPool` de psycopg (entre 1 y 10 conexiones) que se abre la primera vez que se usa.
- **[redis_client.py](Analitycs/service/app/db/redis_client.py)**: el cliente Redis. Se usa **solo como caché**.

### [cache/analytics_cache.py](Analitycs/service/app/cache/analytics_cache.py): el patrón **read-through / cache-aside**

- `cached(key, ttl, loader)`: busca la clave en Redis.
  - Si está (**HIT**), devuelve el JSON guardado.
  - Si no está (**MISS**), ejecuta `loader()`, que consulta PostgreSQL, guarda el resultado con TTL y lo devuelve.
- `invalidate_pattern("admin:analytics:*")`: borra claves usando `SCAN` en lugar de `KEYS`, para no bloquear Redis. El ETL lo llama al terminar.

### [repositories/analytics_repository.py](Analitycs/service/app/repositories/analytics_repository.py): la capa de datos

Contiene **todas las consultas SQL**. Todos los cálculos (COUNT, AVG, GROUP BY, `FILTER`) se hacen **en PostgreSQL**, no en Python. Lo más interesante:

- **Usuarios activos por semana:** `to_char(to_date(activity_date), 'IYYY-IW')`, que agrupa por semana ISO.
- **Promedio por usuario:** una subconsulta con `COUNT(*) GROUP BY user_id` y luego un `AVG` por encima.
- **Promedio de completados:** `COUNT(*) FILTER (WHERE status='completed')`.
- **Porcentajes:** `COUNT(*)*100.0 / NULLIF((SELECT COUNT(*) FROM dim_users),0)`. El `NULLIF` evita dividir por cero.
- **Todos los parámetros van como `%s` o `%(nombre)s`**: son consultas parametrizadas, así que están protegidas contra inyección SQL.

### [services/analytics_service.py](Analitycs/service/app/services/analytics_service.py): la lógica de negocio

Cada método arma su clave de Redis (por ejemplo `admin:analytics:users:total`), llama a `cached(...)` con el método del repositorio correspondiente y da forma al JSON de respuesta. También traduce `last_week`, `last_month`, etc. a un epoch en ms para filtrar por fecha de registro.

### [routers/analytics_router.py](Analitycs/service/app/routers/analytics_router.py): el Controller

Contiene los endpoints bajo `/api/admin/analytics`. No tiene SQL ni lógica: valida los query params con `pattern=` y delega en el service.

| Endpoint | Métrica del requerimiento |
|---|---|
| `GET /users/total` | Usuarios registrados |
| `GET /users/active?period=day\|week\|month\|total&period_key=...` | Usuarios activos |
| `GET /screen-time/age-range?min_age=&max_age=` | Tiempo de pantalla promedio por rango de edad |
| `GET /apps/top5` | Las 5 apps con más tiempo promedio |
| `GET /challenges/summary` | Total de competencias, promedio por usuario y promedio de completadas |
| `GET /tasks/summary` | Promedio de tareas y de tareas completadas por usuario |
| `GET /tasks/by-status?status=completed\|not-completed\|all` | Conteo de tareas por estado |
| `GET /devices` | Usuarios por dispositivo |
| `GET /registration-period?period=last_week\|...\|all` | Usuarios por antigüedad (para el gráfico de barras) |
| `GET /age/average` | Edad promedio |
| `GET /gender` | Porcentaje por género |
| `GET /country?country=` | Porcentaje por país, o global si no se pasa país |

### [dto/analytics_dto.py](Analitycs/service/app/dto/analytics_dto.py)

Modelos Pydantic que describen la forma de cada respuesta. **Ojo: están definidos pero el router no los usa** (no hay `response_model=`).

### `etl/`: el Extract → Transform → Load

- **[etl_firestore_to_postgres.py](Analitycs/service/app/etl/etl_firestore_to_postgres.py)**:
  - **Extract**: recorre Firestore. Los datos reales están **anidados**: `users/{id}/activity`, `users/{id}/appUsage`, `users/{id}/tasks`, `groups/{id}/members` y `groups/{id}/challenges`.
  - **Load**: `upsert_*` usa `INSERT ... ON CONFLICT DO UPDATE / DO NOTHING`. Esto hace al ETL **idempotente**: se puede correr N veces sin duplicar datos.
  - `run_etl()` carga las 6 tablas y después invalida Redis. La invalidación es "best-effort": si Redis está caído, solo deja un warning.
  - La idea es correrlo por **cron** (una vez cada 12 horas, `0 */12 * * *`) con `python -m app.etl.etl_firestore_to_postgres`.
- **[transformers.py](Analitycs/service/app/etl/transformers.py)**: la **T** del ETL.
  - Son funciones **puras** (reciben un dict y devuelven un dict o `None`) que validan cada documento con un modelo Pydantic por tabla.
  - Convierten camelCase a snake_case y los Timestamp de Firestore a epoch ms.
  - Si un documento es inválido (por ejemplo, edad 200 o una fecha mal formada), **lo descartan con un log y el ETL sigue** sin romperse. Esos documentos se cuentan como `skipped`.
  - `device` toma `model` y, si falta, `platform`.
  - **`transform_challenge` siempre devuelve `None`**: en Firestore los desafíos están definidos por grupo y no hay progreso por usuario, así que `fact_challenges` queda vacía por ahora.

### Otros archivos de `service/`

- **[check_firebase_connection.py](Analitycs/service/check_firebase_connection.py)**: script de diagnóstico manual. Prueba las credenciales de Firebase y verifica que existan las colecciones.
- **[tests/test_transformers.py](Analitycs/service/tests/test_transformers.py)**: tests unitarios con pytest de los transformers (casos válidos, inválidos y tipos raros). No necesitan mocks porque las funciones son puras.
- **[pytest.ini](Analitycs/service/pytest.ini)**: configura `pythonpath=.` y `testpaths=tests`.
- **[requirements.txt](Analitycs/service/requirements.txt)**: las dependencias.
- **[service/README.md](Analitycs/service/README.md)**: el paso a paso para levantar todo.

---

## 5. Cómo se levanta

```bash
cd Analitycs && docker compose up -d          # PostgreSQL + Redis
cd service && pip install -r requirements.txt
python -m app.etl.etl_firestore_to_postgres   # opcional: cargar datos
uvicorn app.main:app --reload --port 8000     # API; Swagger en /docs
pytest                                         # tests
```

---

## 6. Problemas y pendientes que conviene conocer (pueden preguntarte por esto)

1. **No hay autenticación.** La spec 001 exige login de admin, token con vencimiento a medianoche y respuesta 401. Nada de eso está implementado todavía.
2. **Desafíos sin datos:** `fact_challenges` queda vacía, así que `/challenges/summary` devuelve 0 o `null`.
3. **El formato de semana no coincide con el README:** el SQL usa `'IYYY-IW'`, que genera `2026-36`, pero el README muestra `2026-W36` como ejemplo. Con el formato del README la consulta devuelve 0.
4. **Tareas "no completadas":** el router las traduce a `status='pending'`. La spec pide `status != 'completed'`.
5. **Validaciones pendientes:** `/users/active` sin `period_key` responde **200 con `{"error": ...}`** cuando debería ser 422. Tampoco se valida que `min_age <= max_age`.
6. **Género:** el código agrupa por el valor crudo del campo. La spec pide 3 categorías fijas más "sin dato".
7. **Top 5 de apps:** no tiene criterio de desempate en el `ORDER BY`, así que el orden puede variar entre llamadas.
8. **Formato de gráficos:** los endpoints de gráficos devuelven listas de objetos. La spec pide el formato `{labels: [...], values: [...]}`.
9. **Zona horaria:** los filtros de período usan UTC fijo. La spec pide usar la zona horaria del cliente.
10. **Registro:** `/registration-period` siempre agrupa por **mes**, aunque se filtre por la última semana.
11. **`check_firebase_connection.py` desactualizado:** busca colecciones de primer nivel (`user_activity`, `app_usage`…) que, según el propio ETL, **no existen**, porque los datos están anidados bajo `users` y `groups`.
12. **README desactualizado:** menciona `postgre.sql` e `indexes.sql`, pero los archivos reales son `tablaGeneralAdmin.sql` y `cache.sql`.
13. **Los DTOs no se usan** en el router, por lo que Swagger no muestra el esquema de las respuestas.

Varios de estos puntos (del 4 al 9) ya están anotados en la spec 001 como **"discrepancias conocidas"**: la spec manda y el código se va a corregir en las fases `/plan` e `/implement`.

---

## 7. Resumen para decir en una frase

> "Es un microservicio FastAPI que expone 13 métricas del Panel Admin. Los datos salen de Firestore y un ETL idempotente con upserts los carga en PostgreSQL, en un modelo estrella de una dimensión y cinco tablas de hechos. Las consultas son SQL agregado y parametrizado, organizadas en capas Router → Service → Repository, con un caché Redis read-through con TTL que el ETL invalida en cada corrida."
