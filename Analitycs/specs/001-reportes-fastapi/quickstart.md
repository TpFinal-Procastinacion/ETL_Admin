# Quickstart / Guía de validación: API de Reportes

**Feature**: `001-reportes-fastapi` | **Fecha**: 2026-09-30 | **Plan**: [plan.md](plan.md)

Esta guía sirve para verificar de punta a punta que el feature cumple el spec. No describe la
implementación: los detalles están en [contracts/reportes-api.md](contracts/reportes-api.md) y
[data-model.md](data-model.md).

## 1. Prerrequisitos

- Docker y Docker Compose, Python 3.11+.
- Proyecto de Firebase con:
  - la cuenta de servicio (`firebase-service-account.json`) en `Analitycs/service/`;
  - la **Web API Key** del proyecto (solo para obtener un token de prueba);
  - un usuario email/contraseña creado en Firebase Auth para el admin, y otro sin rol admin.
- `.env` en `Analitycs/service/` con las variables nuevas (ver
  [plan.md → Configuración](plan.md#configuración-variables-de-entorno-nuevas)).

## 2. Levantar infraestructura y servicio

```powershell
cd Analitycs
docker compose up -d                    # postgres + redis; crea el rol analytics_reader
cd service
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

## 3. Dar rol de admin (una sola vez, tarea del área D)

```powershell
python -c "import firebase_admin; from firebase_admin import credentials, auth; firebase_admin.initialize_app(credentials.Certificate('firebase-service-account.json')); auth.set_custom_user_claims('<UID_ADMIN>', {'admin': True})"
```

## 4. Obtener un ID token de prueba

En producción el Panel Admin obtiene el token con el SDK de Firebase. Para probar a mano:

```powershell
$body = @{ email = "admin@ejemplo.com"; password = "<pass>"; returnSecureToken = $true } | ConvertTo-Json
$r = Invoke-RestMethod -Method Post -ContentType "application/json" -Body $body `
  -Uri "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=<WEB_API_KEY>"
$H = @{ Authorization = "Bearer $($r.idToken)"; "X-Timezone" = "America/Argentina/Buenos_Aires" }
```

Si el claim se asignó después del login, repetí el login para que el token lo incluya.

## 5. Escenarios de validación

| # | Escenario | Comando | Resultado esperado | Cubre |
|---|---|---|---|---|
| V1 | Health público | `irm localhost:8000/health` | `{"status":"ok"}` | — |
| V2 | Sin token | `irm localhost:8000/api/admin/analytics/users/total` | 401 `missing_token` | FR-002, SC-003 |
| V3 | Usuario sin claim admin | Token del usuario común | 403 `not_admin` | FR-020 |
| V4 | Admin OK | `irm .../users/total -Headers $H` | 200 `{"total_users": N}` | FR-003, SC-001 |
| V5 | Falta `X-Timezone` | Solo `Authorization` | 422 `validation_error` | FR-021 |
| V6 | Zona inválida | `X-Timezone: Marte/Olympus` | 422 | FR-019 |
| V7 | Activos semana | `.../users/active?period=week` | `from` = hoy-6, `to` = hoy | FR-004 |
| V8 | Rango de edad invertido | `.../screen-time/age-range?min_age=30&max_age=10` | 422 | FR-019, SC-004 |
| V9 | Rango sin datos | `min_age=110&max_age=120` | `avg_minutes: null, users_count: 0` | Caso límite |
| V10 | Gráficos | `/apps/top5`, `/devices`, `/gender`, `/country`, `/registration-period` | `labels` y `values` de igual largo | FR-016, SC-006 |
| V11 | Género fijo | `/gender` | Exactamente 4 labels | FR-014 |
| V12 | País inexistente | `/country?country=Narnia` | 200, `count: 0`, `percentage: 0.0` | FR-015 |
| V13 | Tareas no completadas | `/tasks/summary?status=not-completed` | Incluye estados ≠ `completed` | FR-009 |
| V14 | Caché HIT | Repetir V4 y mirar `redis-cli KEYS "admin:analytics:*"` | La clave existe y el segundo request no consulta Postgres | FR-022 |
| V15 | Invalidación ETL | `python -m app.etl.etl_firestore_to_postgres` y volver a mirar las claves | No queda ninguna `admin:analytics:*` | FR-022, SC-008 |
| V16 | Sesión de ayer | Test automático con `auth_time` de ayer (no se puede reproducir a mano) | 401 `session_expired` | FR-002, SC-007 |
| V17 | Solo lectura | `docker exec analytics_postgres psql -U analytics_reader -d anti_procrastinacion -c "DELETE FROM dim_users"` | `permission denied` | FR-017, SC-005 |
| V18 | Sin stack trace | Apagar Postgres y Redis y llamar a V4 | 500 `internal_error`, sin SQL ni trace | FR-018 |

## 6. Tests automáticos

```powershell
pytest -m "not integration"      # unit: no necesita Docker
pytest -m integration            # necesita docker compose up; usa la base anti_procrastinacion_test
```

Criterio de salida: todos los tests en verde y los escenarios V1–V18 con el resultado esperado.
