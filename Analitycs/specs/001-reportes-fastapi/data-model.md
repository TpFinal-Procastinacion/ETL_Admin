# Data Model: API de Reportes para el Panel de Administración

**Feature**: `001-reportes-fastapi` | **Fecha**: 2026-09-30 | **Plan**: [plan.md](plan.md)

> **Este feature no modifica el esquema de PostgreSQL.** Las tablas se definen en
> [`tablaGeneralAdmin.sql`](../../tablaGeneralAdmin.sql) y los índices en
> [`cache.sql`](../../cache.sql). Lo único que se agrega en la base es un **rol** de solo lectura
> (`roles.sql`, ver [research R13](research.md#r13-solo-lectura-verificable-fr-017-sc-005)).

## 1. Entidades de lectura (PostgreSQL)

Todas son de **solo lectura** para este feature (FR-017). Solo se listan las columnas que usa
algún reporte.

### `dim_users` — Usuario final

| Campo | Tipo | Uso en reportes | Regla |
|---|---|---|---|
| `user_id` | VARCHAR(128) PK | Denominador de promedios y porcentajes | Siempre presente |
| `gender` | VARCHAR(30) | FR-014 | Fuera de {`Hombre`,`Mujer`,`No binario`} o `NULL` → `Sin dato` |
| `age` | SMALLINT | FR-005, FR-012 | `NULL` se excluye del promedio de edad |
| `country` | VARCHAR(100) | FR-015 | `NULL` → `Sin dato`; el filtro compara con `lower(trim())` |
| `device` | VARCHAR(150) | FR-010 | `NULL` → `Sin dato` |
| `registered_at` | BIGINT (epoch ms) | FR-011 | `NULL` se excluye del gráfico de antigüedad |

### `fact_user_activity` — Actividad diaria

| Campo | Tipo | Uso | Regla |
|---|---|---|---|
| `user_id` | FK → `dim_users` | FR-004 | Se cuenta `DISTINCT` |
| `activity_date` | TEXT `YYYY-MM-DD` | FR-004 | Filtro `BETWEEN desde AND hasta` (ventana móvil, R4) |

### `fact_app_usage` — Uso de apps

| Campo | Tipo | Uso | Regla |
|---|---|---|---|
| `user_id`, `usage_date` | FK / TEXT | FR-005 | Agrupar por usuario y día antes de promediar (R6) |
| `package_name` | VARCHAR | FR-008 | Clave de agrupación del top 5 |
| `app_label` | VARCHAR | FR-008 | Label del gráfico; si es `NULL` se usa `package_name` |
| `minutes_used` | INTEGER | FR-005, FR-008 | ≥ 0 (lo valida el ETL) |

### `fact_challenges` — Competencias/desafíos

| Campo | Tipo | Uso | Regla |
|---|---|---|---|
| `user_id` | FK | FR-006, FR-013 | Denominador = todos los `dim_users` (R5) |
| `status` | VARCHAR | FR-013 | Completado ⇔ `status = 'completed'` |

> ⚠️ Hoy esta tabla **está vacía**: el ETL descarta los desafíos porque Firestore no tiene
> progreso por usuario (ver `transformers.transform_challenge`). Los reportes devuelven 0 o
> `null` hasta que el área A/D defina ese dato. No bloquea este feature.

### `fact_tasks` — Tareas

| Campo | Tipo | Uso | Regla |
|---|---|---|---|
| `user_id` | FK | FR-009 | Denominador = todos los `dim_users` (R5) |
| `status` | VARCHAR | FR-009 | Completada ⇔ `'completed'`; no completada ⇔ `IS DISTINCT FROM 'completed'` |

`fact_user_groups` no la usa ningún reporte de este feature.

## 2. Identidad del administrador (sin persistencia)

Sale del **ID token de Firebase** verificado; no se guarda en ningún lado.

| Claim | Uso | Regla |
|---|---|---|
| `uid` | Log/auditoría | — |
| `admin` | Autorización | Debe ser `true`; si no → 403 |
| `auth_time` | Expiración diaria | Si su fecha local (según `X-Timezone`) es anterior a hoy → 401 `session_expired` |

Asignar el claim `admin` es una tarea operativa del área D (Firebase Admin SDK:
`auth.set_custom_user_claims(uid, {"admin": True})`).

## 3. Contexto de la solicitud

| Dato | Origen | Validación |
|---|---|---|
| Zona horaria | Header `X-Timezone` (IANA) | Obligatorio; `zoneinfo.ZoneInfo(valor)` debe existir → si no, 422 |
| "Hoy" | `datetime.now(ZoneInfo(tz)).date()` | Se usa para ventanas (R4, R9) y para la expiración (R2) |

## 4. Reporte (resultado agregado)

No se persiste. Hay dos formas:

- **Escalar**: `{ "<métrica>": number | null, ...contexto del filtro }`. Ejemplo:
  `{"total_users": 1284}`.
- **Gráfico** (FR-016): `{ "labels": string[], "values": number[], ...arrays paralelos }`.
  Invariante: todos los arrays tienen la misma longitud y el mismo orden.

El detalle por endpoint está en [contracts/reportes-api.md](contracts/reportes-api.md).

## 5. Entrada de caché (Redis)

| Atributo | Valor |
|---|---|
| Clave | `admin:analytics:<reporte>[:<parámetros resueltos>]` |
| Valor | JSON del reporte ya armado |
| TTL | `realtime` 300 s (usuarios activos) · `default` 600 s · `slow` 900 s (género, país, dispositivos, edad, antigüedad) |
| Invalidación | El ETL borra `admin:analytics:*` al terminar cada corrida (FR-022) |

Claves que cambian respecto a la implementación actual:

| Reporte | Clave nueva |
|---|---|
| Usuarios activos | `users:active:{period}:{desde}:{hasta}` (o `users:active:total`) |
| Antigüedad de registro | `registration:{period}:{desde}:{hasta}` (desde = `all` si no hay límite) |
| Tareas | `tasks:summary:{all\|completed\|not-completed}` |
| Screen time | `screen-time:age:{min}-{max}` (sin cambios) |

Ciclo de vida de una entrada: **no existe** → (request con MISS) → **cacheada** → (vence el TTL o
el ETL invalida) → **no existe**.
