from contextlib import nullcontext
import json
import os

import pytest

from monitoring.api.schemas import CustomServiceFieldResponse
from monitoring.services.custom_service_schema import normalize_service_fields
from monitoring.services.custom_service_uniqueness import validate_unique_values
from monitoring.storage.mariadb_manager import MariaDBFileManager


FIELDS = [{"field_key": "address", "label": "Adresse email", "field_kind": "text", "unique_value": True}]


@pytest.mark.parametrize("address", ["contact@example.test", "CONTACT@example.test", "  contact@example.test  ", "\tcontact@example.test\n"])
def test_unique_fields_reject_duplicate_case_and_whitespace(address):
    with pytest.raises(ValueError, match="Adresse email"):
        validate_unique_values(fields=FIELDS, values={"address": address}, record_id="new",
                               records=[{"id": "old", "values": {"address": "contact@example.test"}}])


def test_unique_values_allow_own_record_distinct_addresses_and_empty_optional_fields():
    rows = [{"id": "own", "values": {"address": "contact@example.test"}}]
    validate_unique_values(fields=FIELDS, values={"address": "contact@example.test"}, record_id="own", records=rows)
    validate_unique_values(fields=FIELDS, values={"address": "other@example.test"}, record_id="new", records=rows)
    validate_unique_values(fields=FIELDS, values={"address": ""}, record_id="new", records=rows)
    validate_unique_values(fields=[{**FIELDS[0], "unique_value": False}], values=rows[0]["values"], record_id="new", records=rows)


def test_multiple_unique_fields_are_checked_when_records_are_streamed():
    fields = [*FIELDS, {"field_key": "asset", "label": "Inventaire", "unique_value": True}]
    rows = ({"id": str(index), "values": {"asset": asset}}
            for index, asset in enumerate(["other", "PC-123"]))
    with pytest.raises(ValueError, match="Inventaire"):
        validate_unique_values(fields=fields, values={"address": "new@example.test", "asset": "pc123"},
                               records=rows, record_id="new")


def test_unique_field_contract_survives_schema_and_response_normalization():
    normalized = normalize_service_fields(FIELDS)[0]
    assert normalized["unique_value"] is True
    assert CustomServiceFieldResponse(**normalized).unique_value is True


def manager_fixture(monkeypatch, rows):
    queries = []

    class Cursor:
        query = ""
        def execute(self, query, params):
            self.query = query
            queries.append((query, params))
        def fetchone(self):
            if "SELECT code" in self.query:
                return ("emails",)
            return None
        def fetchall(self):
            return rows if "SELECT id, payload_json" in self.query else []
        def executemany(self, query, params):
            queries.append((query, params))

    class Connection:
        def cursor(self): return nullcontext(Cursor())
        def commit(self): pass
        def rollback(self): pass

    manager = MariaDBFileManager()
    monkeypatch.setattr(manager, "_ensure_database", lambda: None)
    monkeypatch.setattr(manager, "_connect", lambda: nullcontext(Connection()))
    monkeypatch.setattr(manager, "get_custom_service", lambda **kw: {"code": "emails", "fields": FIELDS})
    monkeypatch.setattr(manager, "upsert_custom_service_record_index", lambda **kw: None)
    monkeypatch.setattr(manager, "_init_repositories", lambda: None)
    return manager, queries


def test_storage_checks_uniqueness_before_writing_records_or_history(monkeypatch):
    manager, queries = manager_fixture(monkeypatch, [("existing", json.dumps({"address": "Contact@example.test"}))])
    with pytest.raises(ValueError, match="existe déjà"):
        manager.save_custom_service_record(service_code="emails", values={"address": "contact@example.test"}, children=[])
    assert "FROM custom_services" in queries[0][0] and "FOR UPDATE" in queries[0][0]
    assert "FROM custom_service_records" in queries[1][0]
    assert not any("INSERT" in query or "UPDATE custom_service_records" in query for query, _params in queries)


def test_empty_optional_unique_values_do_not_scan_other_records(monkeypatch):
    manager, queries = manager_fixture(monkeypatch, [])
    manager.save_custom_service_record(service_code="emails", values={"address": ""}, children=[])
    assert not any("SELECT id, payload_json" in query for query, _params in queries)


def test_storage_writes_a_distinct_value_and_automation_uses_the_same_lock_order(monkeypatch):
    manager, queries = manager_fixture(monkeypatch, [("existing", json.dumps({"address": "contact@example.test"}))])
    row = manager.save_custom_service_record(service_code="emails", record_id="new",
                                             values={"address": "other@example.test"}, children=[])
    assert row["values"]["address"] == "other@example.test"
    assert any("INSERT INTO custom_service_records" in query for query, _params in queries)
    queries.clear()
    with manager.record_automation_transaction(service_code="emails", record_id="new", allow_missing=True) as participant:
        assert participant is not None
    assert "FROM custom_services" in queries[0][0]
    assert "FROM custom_service_records" in queries[1][0]


@pytest.mark.skipif(os.getenv('ITOPS_TEST_MARIADB') != '1', reason='requires ITops MariaDB')
def test_unique_values_in_mariadb_transactions_with_temporary_tables(monkeypatch):
    manager = MariaDBFileManager()
    with manager._connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute('CREATE TEMPORARY TABLE custom_services(code VARCHAR(64) PRIMARY KEY) ENGINE=InnoDB')
            cursor.execute('CREATE TEMPORARY TABLE custom_service_fields(service_code VARCHAR(64), unique_value TINYINT) ENGINE=InnoDB')
            for table in ('custom_service_records', 'custom_service_children'):
                cursor.execute(f'CREATE TEMPORARY TABLE schema_{table} LIKE {table}')
                cursor.execute(f'CREATE TEMPORARY TABLE {table} LIKE schema_{table}')
            cursor.execute("INSERT INTO custom_services VALUES ('test_unique'), ('other_module')")
            cursor.execute("INSERT INTO custom_service_fields VALUES ('test_unique',1), ('other_module',1)")
        connection.commit()
        monkeypatch.setattr(manager, '_ensure_database', lambda: None)
        monkeypatch.setattr(manager, '_open_connection', lambda: nullcontext(connection))
        monkeypatch.setattr(manager, 'get_custom_service', lambda **kw: {'code':kw['code'], 'fields':FIELDS})
        monkeypatch.setattr(manager, 'upsert_custom_service_record_index', lambda **kw: None)
        monkeypatch.setattr(manager, 'require_no_sending_record_reminder', lambda **kw: None)
        monkeypatch.setattr(manager, '_validate_relation_unique_value_update', lambda **kw: None)

        def save(key, address, module='test_unique'):
            with manager.record_automation_transaction(service_code=module, record_id=key, allow_missing=True) as store:
                return store.save_custom_service_record(service_code=module, record_id=key,
                                                        values={'address':address}, children=[])

        save('first', 'contact@example.test')
        with pytest.raises(ValueError, match='existe déjà'):
            save('duplicate', ' CONTACT@example.test ')
        assert save('first', 'contact@example.test')['id'] == 'first'
        save('second', 'other@example.test')
        with pytest.raises(ValueError, match='existe déjà'):
            save('second', 'contact@example.test')
        save('separate', 'contact@example.test', 'other_module')
        with connection.cursor() as cursor:
            cursor.execute('SELECT id FROM custom_service_records ORDER BY id')
            assert [row[0] for row in cursor.fetchall()] == ['first', 'second', 'separate']
