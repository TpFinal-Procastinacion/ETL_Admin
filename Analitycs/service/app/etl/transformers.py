"""
Data Transformer — capa T del ETL (Firestore -> tablaGeneralAdmin en PostgreSQL).

Responsabilidad única: tomar un documento CRUDO de Firestore (dict, tal cual
viene de `doc.to_dict()`), validarlo/tiparlo y devolver EXCLUSIVAMENTE los
campos necesarios para las tablas dim_users / fact_* (esquema definido en
`tablaGeneralAdmin.sql`).

Reglas de diseño:
- Nunca lanza excepción hacia el ETL: si un documento es inválido, se loguea
  un warning con el id del documento y se descarta (devuelve None). Así un
  documento corrupto en Firestore NO puede tirar abajo la corrida completa.
- Solo se mapean/retienen los campos que las tablas destino necesitan; ningún
  campo extra de Firestore "se cuela" a Postgres.
- No accede a la red ni a la base de datos: son funciones puras (dict -> dict|None),
  fáciles de testear unitariamente sin mockear Firestore ni Postgres.
"""
import logging
import time
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

logger = logging.getLogger("etl.transformer")

_DATE_RE = r"^\d{4}-\d{2}-\d{2}$"


def _now_ms() -> int:
    return int(time.time() * 1000)


def _to_epoch_ms(value: Any) -> Optional[int]:
    """
    Convierte un valor de fecha de Firestore a epoch milliseconds (int).

    Firestore devuelve los campos de tipo Timestamp como objetos
    `DatetimeWithNanoseconds` (subclase de `datetime.datetime`), no como int.
    Esta función acepta también un int ya en epoch ms (idempotente) o None.
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    # datetime / DatetimeWithNanoseconds tienen .timestamp()
    ts = getattr(value, "timestamp", None)
    if callable(ts):
        return int(value.timestamp() * 1000)
    return None


# ---------------------------------------------------------------------------
# Modelos de validación (uno por tabla destino). Solo declaran los campos que
# realmente existen en tablaGeneralAdmin.sql -> lo que no está acá, no se carga.
# ---------------------------------------------------------------------------

class UserRecord(BaseModel):
    user_id: str = Field(min_length=1)
    gender: Optional[str] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    country: Optional[str] = None
    device: Optional[str] = None
    registered_at: Optional[int] = None
    first_login_at: Optional[int] = None
    last_login_at: Optional[int] = None
    # display_name / email se reciben de Firestore pero NO se persisten en
    # tablaGeneralAdmin: no son necesarios para ningún reporte de analytics
    # (ver Analyticas del admin.txt) y evitamos guardar PII de más.


class ActivityRecord(BaseModel):
    user_id: str = Field(min_length=1)
    activity_date: str = Field(pattern=_DATE_RE)


class AppUsageRecord(BaseModel):
    user_id: str = Field(min_length=1)
    usage_date: str = Field(pattern=_DATE_RE)
    package_name: Optional[str] = None
    app_label: Optional[str] = None
    minutes_used: int = Field(default=0, ge=0)
    over_limit: bool = False
    limit_min: Optional[int] = None
    recorded_at: int = Field(default_factory=_now_ms)


class ChallengeRecord(BaseModel):
    user_id: str = Field(min_length=1)
    challenge_id: str = Field(min_length=1)
    group_id: Optional[str] = None
    title: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    status: Optional[str] = None
    points_reward: Optional[int] = None
    points_earned: Optional[int] = None
    completed_at: Optional[int] = None
    recorded_at: int = Field(default_factory=_now_ms)


class TaskRecord(BaseModel):
    user_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    title: Optional[str] = None
    status: Optional[str] = None
    created_at: Optional[int] = None
    completed_at: Optional[int] = None
    recorded_at: int = Field(default_factory=_now_ms)


class GroupMembershipRecord(BaseModel):
    user_id: str = Field(min_length=1)
    group_id: str = Field(min_length=1)
    group_name: Optional[str] = None
    joined_at: Optional[int] = None
    left_at: Optional[int] = None
    is_active: bool = True

    @field_validator("is_active", mode="before")
    @classmethod
    def _default_true_if_none(cls, v):
        return True if v is None else v


# ---------------------------------------------------------------------------
# Funciones de transformación: dict crudo de Firestore -> dict listo para el
# loader (upsert_*), o None si el registro es inválido (se descarta + log).
# ---------------------------------------------------------------------------

def _safe_validate(model_cls: type[BaseModel], data: dict, doc_id: str, kind: str) -> Optional[dict]:
    try:
        return model_cls(**data).model_dump()
    except ValidationError as exc:
        logger.warning("ETL transform: descartando %s inválido (doc_id=%s): %s",
                        kind, doc_id, exc.errors())
        return None


def transform_user(doc_id: str, d: dict[str, Any]) -> Optional[dict]:
    return _safe_validate(UserRecord, {
        "user_id": doc_id,
        "gender": d.get("gender"),
        "age": d.get("age"),
        "country": d.get("country"),
        # "device" en dim_users representa el modelo de hardware (ver
        # comentario en tablaGeneralAdmin.sql: ej. "Samsung Galaxy A54"),
        # no la plataforma (Android/iOS). La app cliente guarda esto en dos
        # campos separados (platform, model); se prioriza "model" y se cae
        # a "platform" si falta, para no perder el dato en app 100% Android.
        "device": d.get("model") or d.get("platform"),
        "registered_at": _to_epoch_ms(d.get("createdAt")),
        "first_login_at": _to_epoch_ms(d.get("firstLoginAt")),
        "last_login_at": _to_epoch_ms(d.get("lastSync")),
    }, doc_id, "user")


def transform_activity(doc_id: str, d: dict[str, Any]) -> Optional[dict]:
    """
    Firestore real: users/{userId}/activity/{YYYY-MM-DD} -> { active: true }.
    El extractor (etl_firestore_to_postgres.extract_activity) arma "d" con
    userId (del padre) y activityDate (del ID del propio documento) antes
    de llegar acá.
    """
    return _safe_validate(ActivityRecord, {
        "user_id": d.get("userId"),
        "activity_date": d.get("activityDate"),
    }, doc_id, "activity")


def transform_app_usage(doc_id: str, d: dict[str, Any]) -> Optional[dict]:
    return _safe_validate(AppUsageRecord, {
        "user_id": d.get("userId"),
        "usage_date": d.get("usageDate"),
        "package_name": d.get("packageName"),
        "app_label": d.get("appLabel"),
        "minutes_used": d.get("minutesUsed") or 0,
        "over_limit": d.get("overLimit", False),
        "limit_min": d.get("limitMin"),
        "recorded_at": d.get("recordedAt") or _now_ms(),
    }, doc_id, "app_usage")


def transform_challenge(doc_id: str, d: dict[str, Any]) -> Optional[dict]:
    """
    PENDIENTE: groups/{id}/challenges/{id} en Firestore hoy es solo la
    DEFINICIÓN del desafío a nivel de grupo (dailyLimitMin, startDate,
    endDate, status, strictMode) — no incluye userId ni progreso individual
    (points_earned, completed_at). fact_challenges necesita ese progreso
    por usuario, así que se descarta explícitamente hasta que el equipo
    cliente defina/implemente cómo se registra el progreso por usuario.
    """
    logger.info(
        "ETL transform: challenge doc_id=%s descartado (sin progreso "
        "por usuario en Firestore todavía; ver nota en transform_challenge)",
        doc_id,
    )
    return None


def transform_task(doc_id: str, d: dict[str, Any]) -> Optional[dict]:
    return _safe_validate(TaskRecord, {
        "user_id": d.get("userId"),
        "task_id": d.get("taskId"),
        "title": d.get("title"),
        "status": d.get("status"),
        "created_at": _to_epoch_ms(d.get("createdAt")),
        "completed_at": _to_epoch_ms(d.get("completedAt")),
        "recorded_at": _now_ms(),
    }, doc_id, "task")


def transform_user_group(doc_id: str, d: dict[str, Any]) -> Optional[dict]:
    return _safe_validate(GroupMembershipRecord, {
        "user_id": d.get("userId"),
        "group_id": d.get("groupId"),
        "group_name": d.get("groupName"),
        "joined_at": _to_epoch_ms(d.get("joinedAt")),
        "left_at": _to_epoch_ms(d.get("leftAt")),
        "is_active": d.get("isActive", True),
    }, doc_id, "user_group")
