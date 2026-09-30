# Implementation Plan: API de Reportes para el Panel de Administración

**Branch**: `001-reportes-fastapi` | **Date**: 2026-09-30 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-reportes-fastapi/spec.md`

## Summary

Hay que terminar y corregir la API FastAPI que sirve los **13 reportes** del Panel Admin sobre
PostgreSQL, con caché Redis read-through. El código base ya existe, pero no cumple el spec. Este
plan agrega:

- **autenticación con Firebase Auth** (ID token + claim `admin`) validada en un único punto;
- **expiración diaria** de la sesión usando `auth_time`;
- **zona horaria del cliente** por header `X-Timezone`;
- validaciones que devuelven **422** y errores JSON sin stack trace;
- formato **`labels`/`values`** para los gráficos;
- corrección de los cálculos marcados como "discrepancia conocida";
- conexión a PostgreSQL con un **rol de solo lectura**.

El esquema de datos no cambia. Las decisiones técnicas están en [research.md](research.md).

## Technical Context

**Language/Version**: Python 3.11+

**Primary Dependencies**: FastAPI 0.115, psycopg 3.2 + psycopg-pool, redis-py 5.0,
pydantic 2 / pydantic-settings 2.4, firebase-admin 6.5 (ya estaba por el ETL).
Nuevas: `tzdata` (base de zonas horarias en Windows); `httpx` (solo para tests, lo requiere
`TestClient`).

**Storage**: PostgreSQL 16 (base `anti_procrastinacion`, solo lectura desde la API) + Redis 7
(solo caché, TTL de 5 a 15 min).

**Testing**: pytest (ya en uso) + `fastapi.testclient`. Tests de integración contra el
PostgreSQL y Redis del `docker-compose`, sobre la base `anti_procrastinacion_test`.

**Target Platform**: servidor Linux en contenedor o desarrollo local (Windows/Linux); el
consumidor es un navegador (Panel Admin en React).

**Project Type**: web-service (API REST de solo lectura).

**Performance Goals**: con caché HIT, p95 < 50 ms; con caché MISS, p95 < 500 ms para ~10⁴
usuarios y ~10⁶ filas en `fact_app_usage` (estimación del volumen del TP). SC-001: acceso a los
13 reportes en menos de 10 s.

**Constraints**:
- Sin escrituras en `dim_*`/`fact_*`.
- Sin stack traces en las respuestas.
- Sin zona horaria fija del servidor.
- Sin almacenar contraseñas (Principio V).
- Si Redis cae, el servicio sigue respondiendo desde PostgreSQL.

**Scale/Scope**: 1 consumidor (el Panel Admin), pocos administradores simultáneos, 11 endpoints
protegidos que cubren 13 reportes, más `/health`.

## Constitution Check

*GATE: debe pasar antes de la Fase 0; se revisa de nuevo después de la Fase 1.*

| Principio | Qué exige | Cómo lo cumple este plan | Estado |
|---|---|---|---|
| I. Capas independientes | Panel Admin → PostgreSQL solo a través del Módulo de Reportes; nunca Firestore | La API solo lee PostgreSQL/Redis; Firebase se usa solo para verificar tokens, no para leer datos (FR-017) | ✅ |
| II. Offline-first | Aplica a lo personal del usuario final | El spec declara "No aplica" (módulo admin, siempre online) | ✅ N/A |
| III. Backend fuente de verdad | Validar en servidor lo manipulable | La autorización (claim `admin`) y la expiración (`auth_time`) se validan en el servidor, no en el Panel | ✅ |
| IV. Modelado consistente | Epoch ms y TEXT para fechas; ETL idempotente; cambios de modelo documentados | No hay cambios de esquema. Se agrega un rol, no tablas. Se respetan epoch ms y `YYYY-MM-DD`. Se agrega test de idempotencia del ETL | ✅ |
| V. Seguridad y errores | No manejar contraseñas; JWT validado en un único punto; JSON y códigos semánticos; sin stack trace | Firebase Auth (R1); dependencia `require_admin` a nivel de router; handlers globales (R12) | ✅ (**antes ❌**, resuelto en clarificación 2026-09-30) |
| VI. Testing en integración | Tests de integración (JWT inválido → 401) e idempotencia de ETL; sin frameworks nuevos injustificados | R15: tests de auth, reportes, caché e idempotencia; solo se suma `httpx`, que es dependencia de `TestClient` | ✅ |
| VII. Flujo Spec-Kit y contratos entre áreas | constitution → specify → clarify → plan → tasks → implement; contratos con otras áreas confirmados por escrito | El flujo se respeta. **Dependencia con el área D**: asignar el claim `admin` y habilitar el login email/contraseña en Firebase deben quedar confirmados por escrito en el spec **antes de `/implement`** | ⚠️ Condicional |

**Resultado del gate**: **PASA**, con una condición. La violación del Principio V que tenía el
spec original (FR-020) se corrigió en la sesión de clarificación del 2026-09-30. Queda
pendiente, antes de implementar, la confirmación escrita del área D (Principio VII).

**Observaciones que no bloquean** (brechas del módulo previas a este feature):
- La constitución raíz pide una **constitución de módulo** para `Analitycs` y una carpeta
  `/docs`; ninguna existe todavía.
- `README.md` menciona `postgre.sql`/`indexes.sql`, pero los archivos reales son
  `tablaGeneralAdmin.sql`/`cache.sql`.
- `check_firebase_connection.py` busca colecciones que ya no existen.
- `fact_challenges` está vacía hasta que Firestore tenga progreso por usuario.

**Re-check post-diseño (después de la Fase 1)**: data-model, contracts y quickstart no
introducen escrituras, tablas nuevas, lecturas de Firestore ni frameworks nuevos. El resultado
se mantiene: ✅ PASA (con la condición del Principio VII).

## Project Structure

### Documentation (this feature)

```text
specs/001-reportes-fastapi/
├── spec.md              # Spec (actualizado con la clarificación del 2026-09-30)
├── plan.md              # Este archivo
├── research.md          # Fase 0: decisiones R1–R15
├── data-model.md        # Fase 1: entidades de lectura, identidad, caché
├── quickstart.md        # Fase 1: escenarios de validación V1–V18
├── contracts/
│   └── reportes-api.md  # Fase 1: contrato HTTP de los 13 reportes
├── checklists/
│   └── requirements.md
└── tasks.md             # Fase 2 (/speckit-tasks; NO lo crea /speckit-plan)
```

### Source Code

```text
Analitycs/
├── docker-compose.yml             # MOD: monta roles.sql como 3_roles.sql
├── roles.sql                      # NUEVO: rol analytics_reader (solo SELECT)
├── .env.example                   # MOD: variables nuevas
└── service/
    ├── requirements.txt           # MOD: + tzdata, + httpx
    ├── pytest.ini                 # MOD: marker "integration"
    ├── app/
    │   ├── main.py                # MOD: CORS, exception handlers, router protegido
    │   ├── config.py              # MOD: reader DSN, CORS, test DB
    │   ├── auth/                  # NUEVO
    │   │   └── firebase_auth.py   #   require_admin: verifica token, claim admin, auth_time
    │   ├── core/                  # NUEVO
    │   │   ├── errors.py          #   ApiError + handlers 401/403/422/500
    │   │   └── timezone.py        #   get_client_tz (X-Timezone), ventanas de fechas
    │   ├── firebase.py            # NUEVO: init único de firebase_admin (API + ETL)
    │   ├── cache/analytics_cache.py   # MOD: degradar si Redis falla
    │   ├── db/postgres.py         # MOD: pool con el rol reader
    │   ├── dto/analytics_dto.py   # MOD: DTOs según contracts/ (ChartDTO, etc.)
    │   ├── repositories/analytics_repository.py  # MOD: SQL corregido (R4–R10)
    │   ├── services/analytics_service.py         # MOD: claves de caché, tz, formato gráfico
    │   ├── routers/analytics_router.py           # MOD: validaciones, response_model, sin /tasks/by-status
    │   └── etl/etl_firestore_to_postgres.py      # MOD: usa app/firebase.py (sin cambios de lógica)
    └── tests/
        ├── conftest.py            # NUEVO: TestClient, override de auth, DB/Redis de test
        ├── fixtures/seed.sql      # NUEVO: dataset conocido
        ├── test_transformers.py   # existente
        ├── unit/test_timezone.py  # NUEVO
        └── integration/
            ├── test_auth.py       # NUEVO: 401/403/session_expired/422 tz
            ├── test_reports.py    # NUEVO: los 13 reportes vs valores esperados
            ├── test_cache.py      # NUEVO: hit/miss, degradación, invalidación
            └── test_etl_idempotency.py  # NUEVO: upsert x2 sin duplicar
```

**Structure Decision**: se mantiene el proyecto único `Analitycs/service/` con capas
Router → Service → Repository. Solo se suman `auth/`, `core/` y `firebase.py` como módulos
transversales. No se crean proyectos nuevos.

## Configuración (variables de entorno nuevas)

| Variable | Uso | Ejemplo |
|---|---|---|
| `POSTGRES_READER_USER` / `POSTGRES_READER_PASSWORD` | Conexión de la API (solo SELECT) | `analytics_reader` / `changeme_reader` |
| `CORS_ALLOWED_ORIGINS` | Orígenes del Panel Admin | `http://localhost:5173` |
| `FIREBASE_CREDENTIALS_PATH` | (ya existía) ahora también la usa la API para verificar tokens | `./firebase-service-account.json` |
| `POSTGRES_TEST_DB` | Base de los tests de integración | `anti_procrastinacion_test` |

Se eliminan del diseño las variables de admin/contraseña que proponía FR-020 original.

## Corrección de discrepancias conocidas (trazabilidad)

| Discrepancia (spec/checklist) | Decisión | Dónde |
|---|---|---|
| Rango de fechas con UTC fijo | `X-Timezone` + ventanas locales | R3, R4, R9 |
| Género agrupado por valor crudo | 4 categorías fijas | R8 |
| Tareas sin filtro; mapeo a `'pending'` | `status` real; `IS DISTINCT FROM 'completed'` | R10 |
| Top 5 sin desempate | `ORDER BY avg DESC, label ASC, package ASC` | contracts |
| Sin validación de edad; 200 con `{"error"}` | 422 `validation_error` | R12 |
| Gráficos como lista de objetos | `labels`/`values` | R7 |
| Sin login ni 401 | Firebase Auth + `require_admin` | R1, R2 |

## Riesgos

| Riesgo | Mitigación |
|---|---|
| El área D no confirma el claim `admin` | Bloquea `/implement` del módulo de auth; el resto (fixes de reportes) puede avanzar con el override de tests |
| `fact_challenges` vacía | Los reportes devuelven 0 o `null` sin error; se documenta como limitación conocida |
| Volumen mayor al estimado en `fact_app_usage` | Índices existentes + caché; revisar con `EXPLAIN` en tasks |
| Feature 002 (Swagger) pedía un login de prueba propio | Con Firebase ya no hace falta: Swagger usa "Authorize" con el ID token (`HTTPBearer`). Hay que actualizar el spec 002 |

## Complexity Tracking

No hay violaciones de la constitución que justificar. La única que había (Principio V) se
eliminó cambiando el diseño.
