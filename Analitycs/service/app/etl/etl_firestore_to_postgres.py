"""
ETL: Firebase/Firestore -> PostgreSQL (dim_users + tablas fact_*).

Diseño IDEMPOTENTE: usa UPSERT (ON CONFLICT) con las claves naturales
definidas en el requerimiento. Ejecutarlo N veces no duplica datos.

Al finalizar cada corrida, invalida las claves de Redis afectadas para que
el próximo request recalcule contra los datos frescos de PostgreSQL.

El horario de ejecución se configura fuera del script, en el programador del entorno.
"""
import logging
from typing import Any, Iterable, Callable, Optional

import firebase_admin
from firebase_admin import credentials, firestore

from app.config import settings
from app.db.postgres import get_pool
from app.cache.analytics_cache import invalidate_pattern
from app.etl import transformers as T

logger = logging.getLogger("etl.pipeline")


def init_firestore():
    if not firebase_admin._apps:
        cred = credentials.Certificate(settings.firebase_credentials_path)
        firebase_admin.initialize_app(cred)
    return firestore.client()


def _transform_stream(
    raw_docs: Iterable[tuple[str, dict[str, Any]]],
    transform_fn: Callable[[str, dict[str, Any]], Optional[dict]],
) -> tuple[list[dict], int]:
    """
    Aplica la etapa de Transform (app/etl/transformers.py) sobre un stream de
    documentos crudos (doc_id, data). Nunca propaga excepciones: un documento
    inválido o que rompe la validación se descarta y se cuenta como "skipped",
    sin abortar el resto de la corrida del ETL.
    """
    clean: list[dict] = []
    skipped = 0
    for doc_id, data in raw_docs:
        try:
            result = transform_fn(doc_id, data)
        except Exception:  # noqa: BLE001 - un doc corrupto no debe tirar el ETL
            logger.exception("ETL transform: error inesperado en doc_id=%s", doc_id)
            result = None
        if result is None:
            skipped += 1
        else:
            clean.append(result)
    return clean, skipped


def upsert_users(conn, users: Iterable[dict[str, Any]]) -> int:
    sql = """
        INSERT INTO dim_users
            (user_id, gender, age, country, device,
             registered_at, first_login_at, last_login_at, rol)
        VALUES
            (%(user_id)s, %(gender)s, %(age)s,
             %(country)s, %(device)s, %(registered_at)s, %(first_login_at)s,
             %(last_login_at)s, 'User')
        ON CONFLICT (user_id) DO UPDATE SET
            gender         = EXCLUDED.gender,
            age            = EXCLUDED.age,
            country        = EXCLUDED.country,
            device         = EXCLUDED.device,
            last_login_at  = EXCLUDED.last_login_at
    """
    count = 0
    for u in users:
        conn.execute(sql, u)
        count += 1
    return count


def upsert_activity(conn, rows: Iterable[dict[str, Any]]) -> int:
    sql = """
        INSERT INTO fact_user_activity (user_id, activity_date)
        VALUES (%(user_id)s, %(activity_date)s)
        ON CONFLICT (user_id, activity_date) DO NOTHING
    """
    count = 0
    for r in rows:
        conn.execute(sql, r)
        count += 1
    return count


def upsert_app_usage(conn, rows: Iterable[dict[str, Any]]) -> int:
    sql = """
        INSERT INTO fact_app_usage
            (user_id, usage_date, package_name, app_label, minutes_used,
             over_limit, limit_min, recorded_at)
        VALUES
            (%(user_id)s, %(usage_date)s, %(package_name)s, %(app_label)s,
             %(minutes_used)s, %(over_limit)s, %(limit_min)s, %(recorded_at)s)
        ON CONFLICT (user_id, usage_date, package_name) DO UPDATE SET
            minutes_used = EXCLUDED.minutes_used,
            over_limit   = EXCLUDED.over_limit,
            limit_min    = EXCLUDED.limit_min,
            recorded_at  = EXCLUDED.recorded_at
    """
    count = 0
    for r in rows:
        conn.execute(sql, r)
        count += 1
    return count


def upsert_challenges(conn, rows: Iterable[dict[str, Any]]) -> int:
    sql = """
        INSERT INTO fact_challenges
            (user_id, group_id, challenge_id, title, start_date, end_date,
             status, points_reward, points_earned, completed_at, recorded_at)
        VALUES
            (%(user_id)s, %(group_id)s, %(challenge_id)s, %(title)s,
             %(start_date)s, %(end_date)s, %(status)s, %(points_reward)s,
             %(points_earned)s, %(completed_at)s, %(recorded_at)s)
        ON CONFLICT (user_id, challenge_id) DO UPDATE SET
            status         = EXCLUDED.status,
            points_earned  = EXCLUDED.points_earned,
            completed_at   = EXCLUDED.completed_at,
            recorded_at    = EXCLUDED.recorded_at
    """
    count = 0
    for r in rows:
        conn.execute(sql, r)
        count += 1
    return count


def upsert_tasks(conn, rows: Iterable[dict[str, Any]]) -> int:
    sql = """
        INSERT INTO fact_tasks
            (user_id, task_id, title, status, created_at, completed_at, recorded_at)
        VALUES
            (%(user_id)s, %(task_id)s, %(title)s, %(status)s, %(created_at)s,
             %(completed_at)s, %(recorded_at)s)
        ON CONFLICT (user_id, task_id) DO UPDATE SET
            status       = EXCLUDED.status,
            completed_at = EXCLUDED.completed_at,
            recorded_at  = EXCLUDED.recorded_at
    """
    count = 0
    for r in rows:
        conn.execute(sql, r)
        count += 1
    return count


def upsert_user_groups(conn, rows: Iterable[dict[str, Any]]) -> int:
    update = """
        UPDATE fact_user_groups
        SET group_name = COALESCE(%(group_name)s, group_name),
            left_at   = CASE WHEN %(is_active)s THEN NULL ELSE COALESCE(%(left_at)s, left_at) END,
            is_active = %(is_active)s
        WHERE id = (
            SELECT id FROM fact_user_groups
            WHERE user_id = %(user_id)s AND group_id = %(group_id)s
              AND joined_at IS NOT DISTINCT FROM %(joined_at)s
            ORDER BY id
            LIMIT 1
        )
        RETURNING id
    """
    insert = """
        INSERT INTO fact_user_groups
            (user_id, group_id, group_name, joined_at, left_at, is_active)
        VALUES
            (%(user_id)s, %(group_id)s, %(group_name)s, %(joined_at)s,
             CASE WHEN %(is_active)s THEN NULL ELSE CAST(%(left_at)s AS BIGINT) END,
             %(is_active)s)
        RETURNING id
    """
    deactivate_previous = """
        UPDATE fact_user_groups
        SET is_active = FALSE
        WHERE user_id = %(user_id)s AND group_id = %(group_id)s
          AND is_active AND id <> %(current_id)s
    """
    count = 0
    for row in rows:
        current = conn.execute(update, row).fetchone()
        if current is None:
            current = conn.execute(insert, row).fetchone()
        # El snapshot solo conserva el último ingreso. No inferir la fecha de salida anterior.
        conn.execute(deactivate_previous, {**row, "current_id": current[0]})
        count += 1
    return count


def run_etl():
    """
    Corre el pipeline completo Extract -> Transform -> Load para los 6
    orígenes de Firestore que alimentan tablaGeneralAdmin
    (dim_users, fact_user_activity, fact_app_usage, fact_challenges,
    fact_tasks, fact_user_groups).

    Cada bloque sigue el mismo patrón:
      1. extract_*  -> lee documentos crudos de Firestore (doc_id, data).
      2. transformers.transform_*  -> valida/tipa/filtra campos necesarios;
         descarta silenciosamente (con log) los documentos inválidos.
      3. upsert_*   -> hace UPSERT idempotente en PostgreSQL.

    Al finalizar, invalida la cache de Redis (`admin:analytics:*`) para que
    el próximo request a la API recalcule contra los datos frescos.
    """
    db = init_firestore()
    pool = get_pool()

    stats: dict[str, dict[str, int]] = {}

    with pool.connection() as conn:
        users, skipped = _transform_stream(extract_users(db), T.transform_user)
        stats["users"] = {"loaded": upsert_users(conn, users), "skipped": skipped}

        activity, skipped = _transform_stream(extract_activity(db), T.transform_activity)
        stats["activity"] = {"loaded": upsert_activity(conn, activity), "skipped": skipped}

        usage, skipped = _transform_stream(extract_app_usage(db), T.transform_app_usage)
        stats["app_usage"] = {"loaded": upsert_app_usage(conn, usage), "skipped": skipped}

        challenges, skipped = _transform_stream(extract_challenges(db), T.transform_challenge)
        stats["challenges"] = {"loaded": upsert_challenges(conn, challenges), "skipped": skipped}

        tasks, skipped = _transform_stream(extract_tasks(db), T.transform_task)
        stats["tasks"] = {"loaded": upsert_tasks(conn, tasks), "skipped": skipped}

        # Serializa la lectura y reconciliación si coinciden la corrida manual y la programada.
        conn.execute("LOCK TABLE fact_user_groups IN SHARE ROW EXCLUSIVE MODE")
        groups, skipped = _transform_stream(extract_user_groups(db), T.transform_user_group)
        stats["user_groups"] = {"loaded": upsert_user_groups(conn, groups), "skipped": skipped}

    # La invalidación de cache es "best-effort": si Redis todavía no está
    # levantado (ej. durante pruebas iniciales de la conexión a Firebase),
    # no debe hacer fallar una corrida de ETL que sí cargó bien Postgres.
    try:
        invalidate_pattern("admin:analytics:*")
    except Exception:  # noqa: BLE001
        logger.warning("No se pudo invalidar cache Redis (¿está levantado?); "
                        "los datos en PostgreSQL SÍ se cargaron correctamente.")

    total_skipped = sum(s["skipped"] for s in stats.values())
    if total_skipped:
        logger.warning("ETL finalizado con %d documento(s) descartado(s) en total", total_skipped)

    return stats


# ---- Extract: solo lee documentos crudos de Firestore, sin transformar ----
# El mapeo camelCase(Firestore) -> snake_case(Postgres), validación de tipos
# y filtrado de campos necesarios vive en app/etl/transformers.py.
#
# NOTA DE ESQUEMA REAL (actualizado 2026-09-29): no existen colecciones
# top-level "user_activity", "app_usage", "tasks_sync" ni "group_memberships".
# Toda la data vive anidada bajo "users" y "groups":
#   - users/{userId}                         (gender, age, country, platform,
#                                              model, createdAt, lastSync, ...)
#       - users/{id}/activity/{YYYY-MM-DD}     -> {active: true}
#       - users/{id}/appUsage/{docId}          -> {usageDate, packageName,
#                                                   appLabel, minutesUsed,
#                                                   overLimit, limitMin}
#       - users/{id}/tasks/{taskId}            -> {title, status, createdAt,
#                                                   completedAt}
#   - groups/{groupId}                        (name, createdBy, inviteCode, ...)
#       - groups/{id}/challenges/{challengeId}  (definición a nivel GRUPO,
#         sin userId ni progreso individual -> NO alcanza para fact_challenges,
#         que requiere progreso POR USUARIO. Pendiente de definir con el
#         equipo cliente cómo se va a registrar el progreso individual.)
#       - groups/{id}/joinRequests/{requestId}
#       - groups/{id}/members/{userId}          (joinedAt, rank, groupId)
#
# extract_challenges sigue devolviendo los documentos crudos de la
# subcolección de grupo tal cual, PERO transform_challenge los descarta (ver
# transformers.py) hasta que exista progreso por usuario, para no cargar
# datos incompletos/incorrectos a fact_challenges.


def extract_users(db) -> Iterable[tuple[str, dict]]:
    for doc in db.collection("users").stream():
        yield doc.id, doc.to_dict()


def extract_activity(db) -> Iterable[tuple[str, dict]]:
    """
    Lee la subcolección users/{userId}/activity/{YYYY-MM-DD} -> {active: true}.

    El ID del documento ES la fecha (YYYY-MM-DD); el contenido del doc no
    importa para el ETL (con que exista alcanza para marcar "activo ese día"),
    pero igual se arma un dict con userId/activityDate para que
    transform_activity() los lea con el mismo patrón que el resto de tablas.
    """
    for user_doc in db.collection("users").stream():
        user_id = user_doc.id
        for act_doc in user_doc.reference.collection("activity").stream():
            yield act_doc.id, {"userId": user_id, "activityDate": act_doc.id}


def extract_app_usage(db) -> Iterable[tuple[str, dict]]:
    """
    Lee la subcolección users/{userId}/appUsage/{docId} -> {usageDate,
    packageName, appLabel, minutesUsed, overLimit, limitMin}. El userId sale
    del padre (no viene como campo dentro del doc), así que se agrega acá.
    """
    for user_doc in db.collection("users").stream():
        user_id = user_doc.id
        for usage_doc in user_doc.reference.collection("appUsage").stream():
            data = usage_doc.to_dict()
            data.setdefault("userId", user_id)
            yield usage_doc.id, data


def extract_challenges(db) -> Iterable[tuple[str, dict]]:
    """
    Lee la subcolección groups/{groupId}/challenges/{challengeId}.

    OJO: estos documentos son la DEFINICIÓN del desafío a nivel de grupo
    (dailyLimitMin, startDate, endDate, status, strictMode), no el progreso
    de un usuario individual. transform_challenge() los descarta hoy porque
    fact_challenges necesita user_id + points_earned/completed_at por
    usuario, dato que todavía no existe en Firestore.
    """
    for group_doc in db.collection("groups").stream():
        group_id = group_doc.id
        for ch_doc in group_doc.reference.collection("challenges").stream():
            data = ch_doc.to_dict()
            data.setdefault("groupId", group_id)
            data["challengeId"] = ch_doc.id
            yield ch_doc.id, data


def extract_tasks(db) -> Iterable[tuple[str, dict]]:
    """
    Lee la subcolección users/{userId}/tasks/{taskId} -> {title, status,
    createdAt, completedAt}. userId sale del padre, taskId del ID del doc.
    """
    for user_doc in db.collection("users").stream():
        user_id = user_doc.id
        for task_doc in user_doc.reference.collection("tasks").stream():
            data = task_doc.to_dict()
            data.setdefault("userId", user_id)
            data.setdefault("taskId", task_doc.id)
            yield task_doc.id, data


def extract_user_groups(db) -> Iterable[tuple[str, dict]]:
    """Lee participants y joined del Launcher, con fallback para grupos anteriores."""
    for group_doc in db.collection("groups").stream():
        group_id = group_doc.id
        group_data = group_doc.to_dict()
        group_name = group_data.get("name")
        participants = group_data.get("participants")
        if isinstance(participants, list):
            active_ids = {ref.id for ref in participants if hasattr(ref, "id")}
            joined = group_data.get("joined")
            if not isinstance(joined, dict):
                joined = {}
            for user_id in active_ids | joined.keys():
                yield user_id, {
                    "userId": user_id,
                    "groupId": group_id,
                    "groupName": group_name,
                    "joinedAt": joined.get(user_id),
                    "isActive": user_id in active_ids,
                }
            continue
        for m_doc in group_doc.reference.collection("members").stream():
            data = m_doc.to_dict()
            data.setdefault("groupId", group_id)
            data.setdefault("groupName", group_name)
            data["userId"] = m_doc.id
            yield m_doc.id, data


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = run_etl()
    print(f"ETL finalizado: {result}")
