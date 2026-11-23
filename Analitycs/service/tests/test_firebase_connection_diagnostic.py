from types import SimpleNamespace
from unittest.mock import Mock, call

import check_firebase_connection as diagnostic


def test_diagnostic_uses_sources_consumed_by_etl(monkeypatch, capsys):
    user = Mock(id="uid")
    user.to_dict.return_value = {"displayName": "Demo"}
    user.reference.collection.return_value.stream.return_value = []

    group = Mock(id="grupo")
    group.to_dict.return_value = {"participants": [SimpleNamespace(id="uid")]}
    group.reference.collection.return_value.stream.return_value = []

    roots = {}
    for name, document in [("users", user), ("groups", group)]:
        roots[name] = Mock()
        roots[name].stream.return_value = [document]
    db = Mock()
    db.collection.side_effect = roots.__getitem__
    monkeypatch.setattr(diagnostic, "init_firestore", lambda: db)

    assert diagnostic.main() == 0
    assert user.reference.collection.call_args_list == [call("activity"), call("appUsage"), call("tasks")]
    group.reference.collection.assert_called_once_with("challenges")
    output = capsys.readouterr().out
    assert "AVISO users/{uid}/appUsage/{id}: sin registros de origen" in output
    assert "OK groups/{id}: participants y joined" in output


def test_diagnostic_returns_failure_if_firestore_read_fails(monkeypatch, capsys):
    db = Mock()
    db.collection.return_value.stream.side_effect = PermissionError("lectura rechazada")
    monkeypatch.setattr(diagnostic, "init_firestore", lambda: db)

    assert diagnostic.main() == 1
    assert "ERROR al leer users/{uid}: lectura rechazada" in capsys.readouterr().out
