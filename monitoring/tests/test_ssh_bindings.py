"""Exercise the actual joins in memory, without connecting to a deployed inventory."""
import sqlite3

import pytest

from monitoring.repositories.mariadb_ssh_repository import ensure_ssh_schema, resolve_binding


class Cursor(sqlite3.Cursor):
    def execute(self, sql, args=()):
        if "information_schema.COLUMNS" in sql:
            return super().execute("SELECT 'utf8mb4_general_ci'")
        sql = sql.replace(" COLLATE utf8mb4_general_ci", "").replace(" AS BINARY)", " AS TEXT)")
        return super().execute(sql.replace("%s", "?").replace(" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4", ""), args)


@pytest.fixture
def cursor():
    db = sqlite3.connect(":memory:")
    cur = db.cursor(Cursor)
    cur.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE devices(id, dtype, ip);
        CREATE TABLE auth_users(subject, is_active);
        CREATE TABLE auth_roles(code TEXT PRIMARY KEY);
        CREATE TABLE auth_user_roles(subject, role_code);
        CREATE TABLE auth_role_modules(role_code, module_code, permissions_json);
        CREATE TABLE auth_modules(code, is_active);
        INSERT INTO devices VALUES ('1','switch','127.0.0.1');
        INSERT INTO auth_users VALUES ('alice',1);
        INSERT INTO auth_roles VALUES ('tech'),('other');
        INSERT INTO auth_user_roles VALUES ('alice','tech'),('alice','other');
        INSERT INTO auth_modules VALUES ('network_equipment',1);
        INSERT INTO auth_role_modules VALUES ('tech','network_equipment','["ssh_connect"]'),
                                             ('other','network_equipment','{}');
    """)
    ensure_ssh_schema(cur)
    ensure_ssh_schema(cur)
    cur.executescript("""
        INSERT INTO ssh_hosts(device_id,dtype,address,approved_key,enabled)
            VALUES ('1','switch','127.0.0.1','host',1);
        INSERT INTO ssh_accounts VALUES ('a','1','access-ssh','key','k',1);
        INSERT INTO ssh_account_keys(key_id,account_id,public_key,fingerprint,state,verified_at)
            VALUES ('k','a','public','hash','active',CURRENT_TIMESTAMP);
        INSERT INTO ssh_account_roles VALUES ('a','tech');
    """)
    yield cur
    db.close()


def resolve(cur):
    return resolve_binding(cur, subject="alice", dtype="switch", device_id="1")


def test_binding_and_legacy_password(cursor):
    assert resolve(cursor).policy == "confirm"
    cursor.execute("UPDATE ssh_accounts SET method='password',active_key=NULL")
    assert resolve(cursor).slot == "access-ssh"
    assert resolve(cursor).key_id is None


@pytest.mark.parametrize("change", [
    "UPDATE auth_users SET is_active=0",
    "UPDATE auth_modules SET is_active=0",
    "UPDATE ssh_account_roles SET role_code='other'",
    "UPDATE ssh_account_keys SET state='revoked'",
    "UPDATE ssh_hosts SET approved_key=''",
    "UPDATE devices SET ip='127.0.0.2'",
    "DELETE FROM auth_roles WHERE code='tech'",
    "INSERT INTO ssh_accounts VALUES ('b','1','other','password',NULL,1);"
    "INSERT INTO ssh_account_roles VALUES ('b','tech')",
])
def test_fail_closed(cursor, change):
    cursor.executescript(change)
    with pytest.raises(PermissionError):
        resolve(cursor)



def test_authorized_credential_selection(cursor, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from monitoring.config.settings_secrets import SettingsSecretsStore
    from monitoring.services import device_service, ssh_terminal

    monkeypatch.delenv("NMP_SECRETS_MASTER_KEY", raising=False)
    store = SettingsSecretsStore(keyring_impl=None, service_name="test", vault_directory=tmp_path)
    monkeypatch.setattr(device_service, "_secrets_store", lambda: store)
    devices = device_service.DeviceService(object())
    args = dict(dtype="switch", device_id="1", access="ssh")
    devices.set_access_credentials(**args, login="original", password="old")
    devices.set_access_credentials(**args, login="second", password="new", ssh_account_id="b"*32)
    assert devices.get_access_credentials(**args)["login"] == "original"
    assert devices.get_access_credentials(**args, ssh_account_id="b"*32)["login"] == "second"
    with pytest.raises(ValueError):
        devices.get_access_credentials(**args, ssh_account_id="../invalid")
    cursor.execute("UPDATE ssh_accounts SET method='password',active_key=NULL")
    active = dict(action_key="ssh", target_kind="builtin", target_value="ssh", os_scope="Linux")
    params = dict(manager=SimpleNamespace(resolve_ssh_binding=lambda **kw: resolve_binding(cursor, **kw)),
                  devices=devices, subject="alice", fields=[{"field_key":"device_subtype"}],
                  row=dict(device_type="switch", id="1", device_subtype="Linux", ip="127.0.0.1"))
    monkeypatch.setattr(ssh_terminal, "open_terminal", lambda *a, **kw: (a[2], kw["password"]))
    with pytest.raises(PermissionError):
        ssh_terminal.authorized_terminal(**params, actions=[])
    assert ssh_terminal.authorized_terminal(**params, actions=[active])[1] == ("original", "old")
    cursor.execute("UPDATE ssh_accounts SET method='key'")
    with pytest.raises(PermissionError):
        ssh_terminal.authorized_terminal(**params, actions=[active])
