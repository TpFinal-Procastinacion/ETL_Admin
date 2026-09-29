"""
Tests unitarios del Data Transformer (app/etl/transformers.py).

Son funciones puras (dict crudo de Firestore -> dict listo para Postgres,
o None si es inválido), así que NO se necesita mockear Firestore ni
PostgreSQL: se les pasa un dict a mano y se verifica el resultado.

Correr con:
    cd Analitycs/service
    pytest -v
"""
from app.etl import transformers as T


# ---------------------------------------------------------------------------
# transform_user
# ---------------------------------------------------------------------------

def test_transform_user_valido():
    # Esquema real de Firestore (confirmado 2026-09-29): gender/age/country
    # son campos directos; el modelo de hardware viene en "model" (con
    # fallback a "platform"); las fechas llegan como epoch ms (createdAt =
    # registro, lastSync = último login). No existe "firstLoginAt" todavía.
    raw = {
        "gender": "Mujer", "age": 25, "country": "Argentina",
        "platform": "Android", "model": "Samsung Galaxy A54",
        "createdAt": 1_700_000_000_000, "lastSync": 1_700_100_000_000,
        "displayName": "Ana", "email": "ana@test.com",  # deben ser ignorados
    }
    result = T.transform_user("user_1", raw)
    assert result == {
        "user_id": "user_1", "gender": "Mujer", "age": 25,
        "country": "Argentina", "device": "Samsung Galaxy A54",
        "registered_at": 1_700_000_000_000, "first_login_at": None,
        "last_login_at": 1_700_100_000_000,
    }
    # display_name / email NO deben aparecer en el resultado (no se persisten)
    assert "display_name" not in result
    assert "email" not in result


def test_transform_user_device_cae_a_platform_si_falta_model():
    raw = {"platform": "Android"}
    result = T.transform_user("user_1b", raw)
    assert result["device"] == "Android"


def test_transform_user_campos_opcionales_ausentes():
    result = T.transform_user("user_2", {})
    assert result["user_id"] == "user_2"
    assert result["gender"] is None
    assert result["age"] is None


def test_transform_user_edad_invalida_se_descarta():
    assert T.transform_user("user_3", {"age": 200}) is None
    assert T.transform_user("user_4", {"age": -5}) is None


def test_transform_user_sin_doc_id_valido():
    # doc_id vacío no debería poder ocurrir en la práctica (Firestore siempre
    # da un id), pero validamos el guard igual.
    assert T.transform_user("", {"age": 30}) is None


# ---------------------------------------------------------------------------
# transform_activity
# ---------------------------------------------------------------------------

def test_transform_activity_valido():
    result = T.transform_activity("doc1", {"userId": "u1", "activityDate": "2026-09-10"})
    assert result == {"user_id": "u1", "activity_date": "2026-09-10"}


def test_transform_activity_fecha_invalida_se_descarta():
    assert T.transform_activity("doc1", {"userId": "u1", "activityDate": "10-09-2026"}) is None
    assert T.transform_activity("doc1", {"userId": "u1", "activityDate": "not-a-date"}) is None


def test_transform_activity_sin_user_id_se_descarta():
    assert T.transform_activity("doc1", {"activityDate": "2026-09-10"}) is None


# ---------------------------------------------------------------------------
# transform_app_usage
# ---------------------------------------------------------------------------

def test_transform_app_usage_valido():
    raw = {
        "userId": "u1", "usageDate": "2026-09-10", "packageName": "com.instagram.android",
        "appLabel": "Instagram", "minutesUsed": 45, "overLimit": True, "limitMin": 30,
        "recordedAt": 1_700_000_000_000,
    }
    result = T.transform_app_usage("doc1", raw)
    assert result["minutes_used"] == 45
    assert result["over_limit"] is True
    assert result["recorded_at"] == 1_700_000_000_000


def test_transform_app_usage_minutos_negativos_se_descarta():
    raw = {"userId": "u1", "usageDate": "2026-09-10", "minutesUsed": -10}
    assert T.transform_app_usage("doc1", raw) is None


def test_transform_app_usage_minutos_ausentes_default_cero():
    raw = {"userId": "u1", "usageDate": "2026-09-10"}
    result = T.transform_app_usage("doc1", raw)
    assert result["minutes_used"] == 0
    assert result["over_limit"] is False
    assert result["recorded_at"] is not None  # se autogenera


# ---------------------------------------------------------------------------
# transform_challenge
# ---------------------------------------------------------------------------

def test_transform_challenge_se_descarta_sin_progreso_por_usuario():
    # PENDIENTE (ver nota en transformers.py): groups/{id}/challenges/{id}
    # en Firestore hoy solo define el desafío a nivel de GRUPO (sin userId
    # ni points_earned/completed_at por usuario), así que transform_challenge
    # siempre descarta hasta que se implemente el progreso individual.
    raw = {
        "groupId": "g1", "challengeId": "c1", "dailyLimitMin": 30,
        "startDate": "2026-09-01", "endDate": "2026-09-07", "status": "demo",
        "strictMode": False,
    }
    assert T.transform_challenge("doc1", raw) is None


# ---------------------------------------------------------------------------
# transform_task
# ---------------------------------------------------------------------------

def test_transform_task_valido():
    raw = {
        "userId": "u1", "taskId": "t1", "title": "Estudiar", "status": "pending",
        "createdAt": 1_700_000_000_000,
    }
    result = T.transform_task("doc1", raw)
    assert result == {
        "user_id": "u1", "task_id": "t1", "title": "Estudiar", "status": "pending",
        "created_at": 1_700_000_000_000, "completed_at": None,
        "recorded_at": result["recorded_at"],
    }


def test_transform_task_sin_task_id_se_descarta():
    assert T.transform_task("doc1", {"userId": "u1", "status": "pending"}) is None


# ---------------------------------------------------------------------------
# transform_user_group
# ---------------------------------------------------------------------------

def test_transform_user_group_valido():
    raw = {
        "userId": "u1", "groupId": "g1", "groupName": "Grupo A",
        "joinedAt": 1_700_000_000_000, "leftAt": None, "isActive": True,
    }
    result = T.transform_user_group("doc1", raw)
    assert result["is_active"] is True
    assert result["left_at"] is None


def test_transform_user_group_is_active_default_true_si_ausente():
    raw = {"userId": "u1", "groupId": "g1"}
    result = T.transform_user_group("doc1", raw)
    assert result["is_active"] is True


def test_transform_user_group_sin_group_id_se_descarta():
    assert T.transform_user_group("doc1", {"userId": "u1"}) is None


# ---------------------------------------------------------------------------
# Casos generales: tipos completamente inesperados no deben lanzar excepción
# ---------------------------------------------------------------------------

def test_transform_no_lanza_excepcion_con_tipos_raros():
    # age como string no numérico -> debe devolver None, no reventar
    assert T.transform_user("doc1", {"age": "no-soy-un-numero"}) is None
    assert T.transform_app_usage("doc1", {"userId": "u1", "usageDate": "2026-09-10",
                                            "minutesUsed": "abc"}) is None
