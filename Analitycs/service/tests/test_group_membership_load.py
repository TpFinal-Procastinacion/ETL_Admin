import os

import psycopg
import pytest

from app.etl.etl_firestore_to_postgres import upsert_user_groups


@pytest.fixture
def memberships():
    dsn = os.environ.get("ETL_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Definir ETL_TEST_POSTGRES_DSN para probar la carga en PostgreSQL")
    with psycopg.connect(dsn) as conn:
        conn.execute("""
            CREATE TEMP TABLE fact_user_groups (
                id BIGSERIAL PRIMARY KEY,
                user_id VARCHAR(128) NOT NULL,
                group_id VARCHAR(128) NOT NULL,
                group_name VARCHAR(200),
                joined_at BIGINT,
                left_at BIGINT,
                is_active BOOLEAN,
                UNIQUE (user_id, group_id, joined_at)
            )
        """)
        yield conn


def membership(joined_at, *, active=True, left_at=None, group_id="demo"):
    return {
        "user_id": "usuario",
        "group_id": group_id,
        "group_name": "Grupo de prueba",
        "joined_at": joined_at,
        "left_at": left_at,
        "is_active": active,
    }


def snapshot(conn):
    return conn.execute("""
        SELECT group_id, joined_at, left_at, is_active
        FROM fact_user_groups ORDER BY group_id, id
    """).fetchall()


def test_rejoining_between_runs_deactivates_old_entry_without_removing_history(memberships):
    upsert_user_groups(memberships, [membership(1000), membership(1250, group_id="otro")])
    upsert_user_groups(memberships, [membership(2000)])
    upsert_user_groups(memberships, [membership(2000)])

    assert snapshot(memberships) == [
        ("demo", 1000, None, False),
        ("demo", 2000, None, True),
        ("otro", 1250, None, True),
    ]


def test_missing_join_timestamp_reuses_row_and_reconciles_legacy_duplicates(memberships):
    upsert_user_groups(memberships, [membership(None)])
    memberships.execute("""
        INSERT INTO fact_user_groups (user_id, group_id, is_active)
        VALUES ('usuario', 'demo', TRUE)
    """)

    upsert_user_groups(memberships, [membership(None)])
    upsert_user_groups(memberships, [membership(None)])

    assert snapshot(memberships) == [("demo", None, None, True), ("demo", None, None, False)]


def test_departure_with_no_timestamp_keeps_already_known_departure(memberships):
    upsert_user_groups(memberships, [membership(1000, active=False, left_at=1500)])
    upsert_user_groups(memberships, [membership(1000, active=False)])

    assert snapshot(memberships) == [("demo", 1000, 1500, False)]

    upsert_user_groups(memberships, [membership(2000, active=False)])

    assert snapshot(memberships) == [("demo", 1000, 1500, False), ("demo", 2000, None, False)]
