from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from app.etl.etl_firestore_to_postgres import extract_user_groups


def test_reads_launcher_participants_and_keeps_departures_inactive():
    joined_at = datetime(2026, 11, 21, tzinfo=timezone.utc)
    group = Mock(id="demo")
    group.to_dict.return_value = {
        "name": "Grupo de prueba",
        "participants": [SimpleNamespace(id="active")],
        "joined": {"active": joined_at, "former": joined_at},
    }
    db = Mock()
    db.collection.return_value.stream.return_value = [group]

    memberships = dict(extract_user_groups(db))

    assert memberships["active"] == {
        "userId": "active",
        "groupId": "demo",
        "groupName": "Grupo de prueba",
        "joinedAt": joined_at,
        "isActive": True,
    }
    assert memberships["former"]["isActive"] is False
    group.reference.collection.assert_not_called()


def test_reads_legacy_members_when_participants_is_absent():
    group = Mock(id="legacy")
    group.to_dict.return_value = {"name": "Grupo anterior"}
    member = Mock(id="old-user")
    member.to_dict.return_value = {"isActive": False}
    group.reference.collection.return_value.stream.return_value = [member]
    db = Mock()
    db.collection.return_value.stream.return_value = [group]

    assert dict(extract_user_groups(db)) == {
        "old-user": {
            "userId": "old-user",
            "groupId": "legacy",
            "groupName": "Grupo anterior",
            "isActive": False,
        }
    }
