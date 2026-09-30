# FastAPI y Swagger en el sistema de analíticas

## Resumen rápido

- **FastAPI** es el framework Python que implementa y ejecuta la API REST del módulo de reportes.
- **Swagger UI** es una página web para consultar y probar esa API desde el navegador.
- **OpenAPI** es el documento con la descripción estructurada de las rutas, parámetros y respuestas. FastAPI lo genera y Swagger UI lo muestra.

En una frase: **FastAPI atiende las solicitudes del Panel Admin; Swagger ayuda al equipo a entender y probar esas mismas rutas.**

---

## 1. ¿Qué es FastAPI y para qué se usa?

FastAPI es un framework de Python para construir servicios web. Recibe solicitudes HTTP, llama a la función asociada a la ruta y devuelve una respuesta —normalmente JSON—.

En este proyecto, FastAPI es la **puerta de entrada del Panel Admin** a los reportes. El Panel Admin (React) llama a la API; la API consulta Redis o, si hace falta, PostgreSQL. El panel no lee directamente de Firestore ni de PostgreSQL.

```mermaid
flowchart LR
    P[Panel Admin React] -->|HTTP y JSON| A[API FastAPI]
    A -->|cache hit o miss| R[(Redis)]
    A -->|si hay cache miss| D[(PostgreSQL)]
    S[Swagger UI] -->|prueba los mismos endpoints| A
    A -->|genera| O[Documento OpenAPI]
    O -->|describe la API| S
```

### Qué hace en el código actual

| Funcionalidad | Dónde |
|---|---|
| Crea la aplicación FastAPI | [main.py](Analitycs/service/app/main.py): `app = FastAPI(...)` |
| Registra el router de analíticas | [main.py](Analitycs/service/app/main.py): `app.include_router(analytics_router)` |
| Define las rutas HTTP y sus parámetros | [analytics_router.py](Analitycs/service/app/routers/analytics_router.py) |
| Agrupa las rutas bajo `/api/admin/analytics` y la etiqueta `analytics` | [analytics_router.py](Analitycs/service/app/routers/analytics_router.py): `APIRouter(...)` |
| Valida algunos query params | [analytics_router.py](Analitycs/service/app/routers/analytics_router.py): `Query(...)`, por ejemplo `period` y `status` |
| Devuelve JSON al cliente | Las funciones del router delegan en el service y FastAPI serializa el resultado |
| Ofrece una comprobación de salud | [main.py](Analitycs/service/app/main.py): `GET /health` devuelve `{"status": "ok"}` |

Por ejemplo, la ruta `GET /api/admin/analytics/users/total` está definida por el decorador `@router.get("/users/total")`. Su función llama al service; el router no contiene la consulta SQL.

### Qué no hace FastAPI

- No carga datos desde Firestore. Eso lo hace un script ETL independiente.
- No contiene las consultas SQL de los reportes. Están en el repository.
- No es el servidor de desarrollo por sí solo. **Uvicorn** es el servidor ASGI que ejecuta la aplicación FastAPI.

Se suele arrancar desde `Analitycs/service/` con:

```powershell
uvicorn app.main:app --reload --port 8000
```

`app.main:app` significa: importa la variable `app` del módulo `app/main.py`. La opción `--reload` reinicia el servidor cuando detecta cambios y se usa durante el desarrollo.

---

## 2. ¿Qué es Swagger?

En este proyecto, cuando se dice "Swagger", normalmente se habla de **Swagger UI**: una página interactiva que presenta los endpoints de la API y permite ejecutarlos.

Swagger UI se alimenta del documento **OpenAPI**. FastAPI lo genera automáticamente a partir de las rutas, tipos de parámetros, descripciones y modelos de respuesta que tenga registrados.

### Direcciones locales habituales

Con la API ejecutándose en el puerto 8000:

| Dirección | Para qué sirve |
|---|---|
| `http://localhost:8000/docs` | Swagger UI interactivo |
| `http://localhost:8000/redoc` | ReDoc, otra presentación de la documentación |
| `http://localhost:8000/openapi.json` | Documento OpenAPI en formato JSON |

### Funcionalidades de Swagger UI

1. **Descubrir las rutas:** muestra método HTTP, URL y grupos o etiquetas.
2. **Entender los parámetros:** muestra query params, tipos y restricciones que FastAPI conoce.
3. **Probar rutas:** con **Try it out** se completa un parámetro y se envía una solicitud real al servidor. Swagger muestra el código HTTP y el cuerpo de respuesta.
4. **Consultar el contrato:** el documento OpenAPI puede servir como referencia para el frontend y para herramientas compatibles.
5. **Autorizar solicitudes:** si la API declara un esquema de seguridad, Swagger UI puede ofrecer **Authorize** y adjuntar una credencial —por ejemplo, un Bearer token— a las llamadas.

Swagger no calcula las métricas ni es usado por el Panel Admin en producción. Es una herramienta para desarrollo, QA y documentación; las solicitudes que ejecuta sí llegan a FastAPI.

---

## 3. Ejemplo del recorrido de una solicitud

Al pedir el total de usuarios:

1. React o Swagger manda `GET /api/admin/analytics/users/total` a FastAPI.
2. La función de esa ruta llama a `AnalyticsService`.
3. El service mira Redis. Si hay un resultado vigente, lo devuelve.
4. Si no hay resultado en caché, el service pide el dato a `AnalyticsRepository`, que ejecuta el SQL contra PostgreSQL.
5. El resultado se guarda en Redis y vuelve por FastAPI como JSON.

```mermaid
sequenceDiagram
    participant C as Panel React o Swagger
    participant F as FastAPI / Router
    participant S as AnalyticsService
    participant R as Redis
    participant P as PostgreSQL
    C->>F: GET /api/admin/analytics/users/total
    F->>S: total_users()
    S->>R: Buscar clave de caché
    alt Cache HIT
        R-->>S: Resultado guardado
    else Cache MISS
        R-->>S: Sin resultado
        S->>P: Ejecutar consulta SQL
        P-->>S: Conteo
        S->>R: Guardar resultado con TTL
    end
    S-->>F: Resultado
    F-->>C: JSON + código HTTP
```

---

## 4. Estado actual y cosas que conviene no confundir

- El código crea FastAPI sin cambiar las rutas predeterminadas de documentación; por eso FastAPI ofrece `/docs`, `/redoc` y `/openapi.json` en su configuración actual.
- El router tiene `tags=["analytics"]`, así que sus rutas aparecen agrupadas bajo esa etiqueta.
- Los modelos Pydantic están definidos en [analytics_dto.py](Analitycs/service/app/dto/analytics_dto.py), pero las rutas no los conectan con `response_model=`. Por eso, hoy Swagger no conoce con precisión el esquema esperado de todas las respuestas. Ejecutar **Try it out** puede mostrar el resultado real, aunque la documentación del esquema de respuesta sea incompleta.
- En el código actual no se registra un esquema Bearer ni una dependencia de autenticación para los reportes. Por tanto, **no hay que asumir que Authorize o la protección de endpoints ya están implementados**.
- La especificación de Swagger está en [spec.md](Analitycs/specs/002-swagger-docs/spec.md). El plan del feature de reportes propone autenticación con Firebase ID token y custom claim `admin: true`; la spec de Swagger aún menciona un login de prueba propio, así que ese documento deberá alinearse antes de implementar ambos features.
- La spec 002 también pide poder habilitar o deshabilitar la documentación según el entorno. El `main.py` actual todavía no muestra esa configuración.

---

## 5. Diferencia clave

| FastAPI | Swagger UI |
|---|---|
| Es el framework que recibe y responde solicitudes de la API. | Es una interfaz web que documenta y permite probar la API. |
| Forma parte del servicio que consume el Panel Admin. | La usa el equipo para explorar y probar; no reemplaza al Panel Admin. |
| Ejecuta las funciones de las rutas y coordina la respuesta. | Genera solicitudes HTTP hacia esas rutas cuando se usa **Try it out**. |
| El archivo principal es [main.py](Analitycs/service/app/main.py). | Se abre habitualmente en `/docs`; FastAPI genera el OpenAPI que Swagger UI representa. |

## Para explicarlo oralmente

> "FastAPI es el framework Python que expone los reportes como endpoints REST para el Panel Admin. Swagger UI es la documentación interactiva generada a partir del contrato OpenAPI de FastAPI; la usamos para ver parámetros y probar las rutas desde el navegador. Swagger no reemplaza a FastAPI: cuando probamos una ruta, Swagger le manda una solicitud HTTP real al servicio."
