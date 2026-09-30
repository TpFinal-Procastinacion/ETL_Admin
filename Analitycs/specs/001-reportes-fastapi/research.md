# Research: API de Reportes para el Panel de Administración

**Feature**: `001-reportes-fastapi` | **Fecha**: 2026-09-30 | **Plan**: [plan.md](plan.md)

Cada decisión sigue el formato **Decisión / Razón / Alternativas consideradas**.

---

## R1. Autenticación del administrador

- **Decisión**: Firebase Authentication. El Panel Admin hace login con el SDK web de Firebase y
  envía el **ID token** en `Authorization: Bearer <token>`. El servicio lo verifica con
  `firebase_admin.auth.verify_id_token()` en **una única dependencia FastAPI** (`require_admin`),
  aplicada a nivel de router. Es admin quien tiene el custom claim `admin: true`.
  - Sin token, token inválido o token vencido: **401**.
  - Token válido sin claim `admin`: **403**.
- **Razón**: el Principio V prohíbe que el equipo maneje o almacene contraseñas y exige validar
  el JWT en un único punto centralizado. `firebase-admin` ya es dependencia del ETL, así que no
  se agrega ninguna librería. Resuelto en la sesión de clarificación del 2026-09-30.
- **Alternativas consideradas**:
  - Cuenta única en variables de entorno con hash bcrypt y JWT propio (FR-020 original):
    descartada porque viola el Principio V.
  - Tabla de admins en PostgreSQL: descartada por lo mismo, y porque agrega modelo de datos.

## R2. Expiración de sesión a medianoche (FR-002, SC-007)

- **Decisión**: el ID token de Firebase dura 1 hora y el SDK lo renueva solo, así que no sirve
  su `exp`. En cambio se usa el claim **`auth_time`** (momento en que el usuario hizo login):
  `fecha_local(auth_time, tz) < fecha_local(ahora, tz)` → **401** con `code: "session_expired"`.
  El Panel Admin, al recibir ese código, hace `signOut()` y vuelve a pedir login.
- **Razón**: cumple "vence a las 00:00 sin importar la hora de login" sin guardar estado de sesión
  en el servidor.
- **Alternativas consideradas**:
  - Guardar sesiones en Redis: agrega estado y contradice que Redis sea solo caché.
  - Confiar en que el frontend cierre sesión a medianoche: no verificable del lado servidor.

## R3. Zona horaria vigente del cliente (FR-002, FR-021)

- **Decisión**: header obligatorio **`X-Timezone`** con nombre IANA (ej.
  `America/Argentina/Buenos_Aires`) en todas las rutas protegidas. Se valida con `zoneinfo`; si
  falta o es inválido → **422**. Se agrega la dependencia `tzdata` porque Windows no trae base
  de zonas horarias.
- **Razón**: el navegador la obtiene con `Intl.DateTimeFormat().resolvedOptions().timeZone`. Es
  la zona "vigente al momento de la solicitud" (no la del login) y no hay zona fija del servidor.
- **Alternativas consideradas**:
  - Query param `tz`: ensucia todas las URLs y las claves de caché.
  - Guardarla en el token al hacer login: con Firebase no se controla el contenido del token, y
    dejaría de ser la zona "vigente".
  - Offset numérico (`-03:00`): no maneja horario de verano.

## R4. Ventanas de período para usuarios activos (FR-004)

- **Decisión**: ventana **móvil** calculada con "hoy" en la zona del cliente (sesión 2026-09-30):

  | `period` | Rango de `activity_date` |
  |---|---|
  | `day` | `hoy` |
  | `week` | `hoy-6` … `hoy` (7 días) |
  | `month` | `hoy-29` … `hoy` (30 días) |
  | `total` | sin acotar |

  SQL: `WHERE activity_date BETWEEN %s AND %s`. Como el formato es `YYYY-MM-DD`, la comparación
  de texto equivale a la de fechas y usa el índice `idx_fua_activity_date`.
- **Razón**: coincide con el escenario de aceptación 2 del spec ("últimos 7 días").
- **Alternativas consideradas**: semana ISO / mes calendario con `period_key` (implementación
  actual). Descartada por decisión del equipo. Se elimina el parámetro `period_key`.

## R5. Denominador de los promedios "por usuario" (FR-006, FR-009, FR-013)

- **Decisión**: dividir por **todos** los usuarios de `dim_users` (los que no tienen registros
  cuentan como 0):
  `COUNT(*) FILTER (WHERE <condición>) * 1.0 / NULLIF((SELECT COUNT(*) FROM dim_users), 0)`.
  Si no hay usuarios → `null`.
- **Razón**: decisión de la sesión 2026-09-30; refleja el promedio real de la base.
- **Alternativas consideradas**: `AVG` sobre `GROUP BY user_id` (actual). Descartada porque
  ignora a los usuarios sin registros e infla el promedio.

## R6. Promedio de tiempo en pantalla por rango de edad (FR-005)

- **Decisión**: promedio de **minutos totales por usuario y por día**: primero
  `SUM(minutes_used) GROUP BY user_id, usage_date`, después `AVG` de eso. Se devuelve también
  `users_count` para distinguir "sin datos" (`avg_minutes: null`, `users_count: 0`) de
  "promedio 0".
  - Validación: `0 ≤ min_age ≤ max_age ≤ 120`; si no se cumple → 422.
- **Razón**: "tiempo en pantalla de los usuarios" es el tiempo diario de una persona, no el de
  cada fila app+día. El `AVG(minutes_used)` actual lo subestima.
- **Alternativas consideradas**: `AVG(minutes_used)` por fila (actual).

## R7. Formato de respuesta para gráficos (FR-016, SC-006)

- **Decisión**: los 5 reportes de gráfico devuelven
  `{"labels": [...], "values": [...]}`, más arrays paralelos opcionales (`percentages`,
  `package_names`). Los `NULL` se muestran con la etiqueta **`"Sin dato"`**.
- **Razón**: es el formato que consumen directamente Chart.js y Recharts.
- **Alternativas consideradas**: lista de objetos (actual), que obliga a transformar en el
  frontend.

## R8. Categorías de género (FR-014)

- **Decisión**: categorías fijas `Hombre`, `Mujer`, `No binario` y `Sin dato`; cualquier otro
  valor o `NULL` cae en `Sin dato`. Siempre se devuelven las 4, aunque tengan 0, usando
  `VALUES (...) LEFT JOIN`. Porcentaje sobre el total de `dim_users`, así que suman 100%.
- **Razón**: FR-014, y un gráfico de torta estable.
- **Alternativas consideradas**: agrupar por valor crudo (actual).

## R9. Antigüedad de registro (FR-011)

- **Decisión**: la granularidad de los buckets depende del período. Los buckets vacíos se
  completan con 0 usando `generate_series`. La conversión de fecha usa
  `to_timestamp(registered_at/1000.0) AT TIME ZONE %(tz)s`.

  | `period` | Desde | Bucket | Label |
  |---|---|---|---|
  | `last_week` | hoy-6 | día | `YYYY-MM-DD` |
  | `last_month` | hoy-29 | semana (lunes) | `YYYY-MM-DD` |
  | `last_3_months` | hoy-89 | semana (lunes) | `YYYY-MM-DD` |
  | `last_year` | hoy-364 | mes | `YYYY-MM` |
  | `all` | primer registro | mes | `YYYY-MM` |

- **Razón**: el escenario de aceptación 4 pide buckets tipo "por semana" para el último mes. El
  código actual siempre agrupa por mes, lo que deja 1 sola barra para la última semana.
- **Alternativas consideradas**: bucket fijo mensual (actual).

## R10. Tareas con filtro de estado (FR-009)

- **Decisión**: un solo endpoint `GET /tasks/summary?status=all|completed|not-completed`.
  - `avg_tasks_per_user`: promedio de tareas del subconjunto filtrado.
  - `avg_completed_tasks_per_user`: siempre `status = 'completed'`.
  - "No completadas" = `status IS DISTINCT FROM 'completed'`, que incluye `NULL`.

  Se elimina `/tasks/by-status`, que no corresponde a ninguno de los 13 reportes.
- **Razón**: FR-009 pide ambos valores "en una misma respuesta"; los Supuestos definen
  `!= 'completed'`.
- **Alternativas consideradas**: mantener `/tasks/by-status` con el mapeo a `'pending'` (bug).

## R11. Caché Redis (FR-022)

- **Decisión**: se mantiene el read-through actual con prefijo `admin:analytics:` y estos
  cambios:
  1. Las claves dependientes de fecha incluyen el **rango ya resuelto**, no el nombre de la zona
     (ej. `users:active:week:2026-09-24:2026-09-30`). Así, dos zonas con el mismo "hoy"
     comparten la entrada.
  2. Si Redis no responde, se **degrada** a consultar PostgreSQL y se loguea un warning, en vez
     de devolver 500.
  3. TTLs sin cambios (5/10/15 min). El ETL sigue invalidando `admin:analytics:*`.
- **Razón**: el caché es una optimización, no una fuente de verdad (Entidades Clave del spec).
- **Alternativas consideradas**: poner la zona horaria en la clave (duplica entradas sin
  necesidad).

## R12. Errores y códigos HTTP (FR-018, FR-019)

- **Decisión**: todas las respuestas de error tienen el formato
  `{"code": "<snake_case>", "detail": "<mensaje legible>"}`.
  - Handler para `RequestValidationError` → 422 `validation_error` (con lista `errors` de
    campo y mensaje, sin eco del input).
  - Validaciones de negocio → 422.
  - Handler genérico para `Exception` → 500 `internal_error` (loguea el stack, no lo devuelve).
- **Razón**: FR-018 y el Principio V (no exponer stack traces ni nombres de tablas).

## R13. Solo lectura verificable (FR-017, SC-005)

- **Decisión**: la API se conecta a PostgreSQL con un rol **`analytics_reader`** que solo tiene
  `SELECT` sobre `dim_*`/`fact_*`; el ETL sigue usando el rol dueño. El rol se crea en un script
  nuevo `roles.sql`, montado en Docker como `3_roles.sql`. Nuevas variables:
  `POSTGRES_READER_USER` y `POSTGRES_READER_PASSWORD`.
- **Razón**: garantiza SC-005 por diseño (mínimo privilegio), no solo por revisión de código.
- **Alternativas consideradas**: mismo usuario para API y ETL (actual); cumple solo por
  disciplina.

## R14. CORS

- **Decisión**: `CORSMiddleware` con orígenes leídos de `CORS_ALLOWED_ORIGINS` (lista separada
  por comas). Headers permitidos: `Authorization` y `X-Timezone`. Nunca `*` junto con
  credenciales.
- **Razón**: el Panel Admin (React) llama desde el navegador en otro origen.

## R15. Estrategia de testing (Principio VI)

- **Decisión**: `pytest` (ya en uso) + `fastapi.testclient.TestClient`, que requiere `httpx`
  (solo como dependencia de test; no es un framework nuevo).
  - **Unit**: transformers (existentes), cálculo de ventanas de fecha, validación de zona horaria.
  - **Integración** (`@pytest.mark.integration`): contra PostgreSQL y Redis reales del
    `docker-compose`, sobre la base `anti_procrastinacion_test` con un dataset semilla conocido.
    Cubre:
    - auth: sin token → 401, sin claim → 403, `auth_time` de ayer → 401;
    - los 13 reportes contra valores calculados a mano;
    - filtros inválidos → 422;
    - hit/miss de caché;
    - **idempotencia del ETL** (correr `upsert_*` dos veces no cambia los conteos) e
      invalidación.
  - Firebase se reemplaza con `app.dependency_overrides` / monkeypatch de `verify_id_token`,
    sin llamadas reales.
- **Razón**: el Principio VI exige tests de integración en los puntos de contacto (JWT inválido
  → 401) y de idempotencia en los ETL.
- **Alternativas consideradas**: `fakeredis` y `testcontainers`, descartados porque serían
  librerías nuevas sin necesidad documentada.
