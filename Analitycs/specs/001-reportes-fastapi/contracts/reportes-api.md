# Contrato: API de Reportes del Panel Admin

**Feature**: `001-reportes-fastapi` | **Fecha**: 2026-09-30 | **Consumidor**: Panel Admin (React)

La especificación OpenAPI la genera FastAPI en `/openapi.json` y se puede probar en `/docs`.
Este documento es el contrato **acordado** que el código debe cumplir.

## Convenciones comunes

**Base URL**: `/api/admin/analytics`

**Headers obligatorios** en todos los endpoints salvo `/health`:

| Header | Ejemplo | Si falta o es inválido |
|---|---|---|
| `Authorization` | `Bearer <Firebase ID token>` | 401 |
| `X-Timezone` | `America/Argentina/Buenos_Aires` | 422 |

**Formato de error** (todos los códigos ≠ 2xx):

```json
{ "code": "session_expired", "detail": "La sesión venció a las 00:00. Volvé a iniciar sesión." }
```

| HTTP | `code` | Cuándo |
|---|---|---|
| 401 | `missing_token` | No hay header `Authorization: Bearer` |
| 401 | `invalid_token` | Firma, emisor o formato inválido, o token vencido o revocado |
| 401 | `session_expired` | `auth_time` es de un día anterior en la zona `X-Timezone` |
| 403 | `not_admin` | Token válido sin claim `admin: true` |
| 422 | `validation_error` | Parámetro o header inválido; incluye `errors: [{"field", "message"}]` |
| 500 | `internal_error` | Error no controlado; **nunca** incluye stack trace ni SQL |

**Orden de validación**: auth (401/403) → zona horaria y parámetros (422) → reporte.

**Nulos**: un valor `null` en una métrica significa "sin datos" (distinto de `0`). En los gráficos,
los valores `NULL` de la base aparecen con el label `"Sin dato"`.

---

## Mapa de los 13 reportes

| # | Reporte (del requerimiento original) | FR | Endpoint |
|---|---|---|---|
| 1 | Usuarios registrados | FR-003 | `GET /users/total` |
| 2 | Usuarios activos día/semana/mes/total | FR-004 | `GET /users/active` |
| 3 | Tiempo en pantalla por rango de edad | FR-005 | `GET /screen-time/age-range` |
| 4 | Promedio de competencias por usuario | FR-006 | `GET /challenges/summary` |
| 5 | Total de competencias | FR-007 | `GET /challenges/summary` |
| 6 | Top 5 apps por tiempo en pantalla | FR-008 | `GET /apps/top5` |
| 7 | Promedio de tareas / tareas realizadas por usuario | FR-009 | `GET /tasks/summary` |
| 8 | Usuarios por dispositivo | FR-010 | `GET /devices` |
| 9 | Usuarios por antigüedad de registro | FR-011 | `GET /registration-period` |
| 10 | Edad promedio | FR-012 | `GET /age/average` |
| 11 | Promedio de desafíos completados por usuario | FR-013 | `GET /challenges/summary` |
| 12 | Porcentaje por género | FR-014 | `GET /gender` |
| 13 | Porcentaje por país | FR-015 | `GET /country` |

---

## Endpoints

### `GET /users/total`

```json
{ "total_users": 1284 }
```

### `GET /users/active`

| Query | Valores | Default |
|---|---|---|
| `period` | `day` \| `week` \| `month` \| `total` | obligatorio |

Las ventanas son móviles e incluyen hoy: `week` = 7 días, `month` = 30 días.

```json
{ "period": "week", "from": "2026-09-24", "to": "2026-09-30", "active_users": 512 }
```

Con `period=total`, `from` y `to` valen `null`.

### `GET /screen-time/age-range`

| Query | Regla |
|---|---|
| `min_age` | entero, 0–120 |
| `max_age` | entero, 0–120, `>= min_age` (si no → 422) |

`avg_minutes` es el promedio de minutos por usuario y por día.

```json
{ "min_age": 16, "max_age": 20, "avg_minutes": 187.4, "users_count": 143 }
```

Sin datos: `{"min_age": 60, "max_age": 70, "avg_minutes": null, "users_count": 0}`.

### `GET /apps/top5` *(gráfico)*

Como máximo 5 elementos. Orden: `avg_minutes DESC, label ASC, package_name ASC`.

```json
{
  "labels": ["Instagram", "TikTok", "YouTube", "WhatsApp", "X"],
  "values": [63.4, 58.1, 44.0, 31.7, 20.2],
  "package_names": ["com.instagram.android", "com.zhiliaoapp.musically",
                    "com.google.android.youtube", "com.whatsapp", "com.twitter.android"]
}
```

### `GET /challenges/summary`

Los promedios se calculan sobre todos los usuarios registrados.

```json
{
  "total_challenges": 3120,
  "avg_challenges_per_user": 2.43,
  "avg_completed_challenges_per_user": 1.12
}
```

### `GET /tasks/summary`

| Query | Valores | Default |
|---|---|---|
| `status` | `all` \| `completed` \| `not-completed` | `all` |

- `avg_tasks_per_user`: tareas del subconjunto filtrado ÷ usuarios registrados.
- `avg_completed_tasks_per_user`: siempre `status = 'completed'`.

```json
{ "status_filter": "not-completed", "avg_tasks_per_user": 1.8, "avg_completed_tasks_per_user": 2.9 }
```

### `GET /devices` *(gráfico)*

Orden: `values DESC, label ASC`.

```json
{ "labels": ["Samsung Galaxy A54", "Motorola G84", "Sin dato"], "values": [410, 322, 17] }
```

### `GET /registration-period` *(gráfico de barras)*

| Query | Valores | Default |
|---|---|---|
| `period` | `last_week` \| `last_month` \| `last_3_months` \| `last_year` \| `all` | `all` |

`granularity` es `day`, `week` o `month`. Los buckets sin registros aparecen con valor 0 (ver
[research R9](../research.md#r9-antigüedad-de-registro-fr-011)).

```json
{
  "period": "last_month",
  "granularity": "week",
  "labels": ["2026-08-31", "2026-09-07", "2026-09-14", "2026-09-21", "2026-09-28"],
  "values": [12, 30, 0, 18, 7]
}
```

### `GET /age/average`

```json
{ "avg_age": 22.7, "users_with_age": 1190 }
```

### `GET /gender` *(gráfico de torta)*

Siempre devuelve estas 4 categorías, en este orden. Los porcentajes suman 100 (± redondeo).

```json
{
  "labels": ["Hombre", "Mujer", "No binario", "Sin dato"],
  "values": [600, 580, 60, 44],
  "percentages": [46.73, 45.17, 4.67, 3.43]
}
```

### `GET /country` *(gráfico de torta, o detalle de un país)*

| Query | Regla |
|---|---|
| `country` | opcional, 1–100 caracteres; se compara sin distinguir mayúsculas y sin espacios en los extremos |

Sin filtro:

```json
{
  "labels": ["Argentina", "Uruguay", "Sin dato"],
  "values": [800, 300, 184],
  "percentages": [62.31, 23.36, 14.33]
}
```

Con `country=argentina`:

```json
{ "country": "Argentina", "count": 800, "percentage": 62.31, "total_users": 1284 }
```

Si el país no tiene usuarios: `{"country": "Chile", "count": 0, "percentage": 0.0, "total_users": 1284}`,
con HTTP 200, no 404.

### `GET /health` *(público, sin auth)*

```json
{ "status": "ok" }
```

---

## Cambios respecto a la implementación actual (breaking)

| Antes | Ahora |
|---|---|
| Sin autenticación | `Authorization` + `X-Timezone` obligatorios |
| `/users/active?period_key=...` | Se elimina `period_key`; ventana móvil |
| `/users/active` sin `period_key` → 200 `{"error": ...}` | 422 `validation_error` |
| `/tasks/by-status` | **Eliminado**; se usa `/tasks/summary?status=` |
| Gráficos como lista de objetos | `labels` / `values` |
| `age_range: "16-20"` | `min_age` y `max_age` por separado, más `users_count` |
