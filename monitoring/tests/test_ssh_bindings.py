"""Exercise the actual joins in memory, without connecting to a deployed inventory."""
import sqlite3

import pytest

from monitoring.repositories.mariadb_ssh_repository import ensure_ssh_schema, resolve_binding


class Cursor(sqlite3.Cursor):
    def executemany(self, sql, args):
        return super().executemany(sql.replace("%s", "?"), args)

    def execute(self, sql, args=()):
        if "information_schema.COLUMNS" in sql:
            return super().execute("SELECT 'utf8mb4_general_ci'")
        sql = sql.replace(" COLLATE utf8mb4_general_ci", "").replace(" AS BINARY)", " AS TEXT)")
        return super().execute(sql.replace(" FOR UPDATE", "").replace("%s", "?").replace(" ENGINE=InnoDB DEFAULT CHARSET=utf8mb4", ""), args)


@pytest.fixture
def cursor():
    db = sqlite3.connect(":memory:")
    cur = db.cursor(Cursor)
    cur.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE devices(id, dtype, ip, name, subtype, custom_data);
        CREATE TABLE auth_users(subject, is_active);
        CREATE TABLE auth_roles(code TEXT PRIMARY KEY);
        CREATE TABLE auth_user_roles(subject, role_code);
        CREATE TABLE auth_role_modules(role_code, module_code, permissions_json);
        CREATE TABLE auth_modules(code, is_active);
        INSERT INTO devices VALUES ('1','switch','127.0.0.1','Test','Linux','{}');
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


def test_policy_inventory_separates_verified_key_and_personal_enrollment(cursor):
    from monitoring.repositories.mariadb_ssh_repository import policy_inventory
    row, = policy_inventory(cursor)["devices"]
    assert row["primary_enabled"] and row["verified_key"] and not row["enrollment"]
    cursor.execute("UPDATE ssh_account_keys SET verified_at=NULL")
    cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1','itops-enroll','key1','pub','fingerprint')")
    row, = policy_inventory(cursor)["devices"]
    assert not row["verified_key"] and row["enrollment"] and not row["managed_keys"]
    cursor.execute("INSERT INTO ssh_key_managers VALUES ('1','key1','host',0)")
    assert not policy_inventory(cursor)["devices"][0]["collection_prepared"]
    cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1','ic-tech-0123456789abcdef','key2','pub','fingerprint')")
    assert policy_inventory(cursor)["devices"][0]["collection_prepared"]
    cursor.execute("UPDATE ssh_hosts SET approved_key='changed'")
    assert not policy_inventory(cursor)["devices"][0]["collection_prepared"]


def test_personal_transfer_requires_consent_and_preserves_recovery_key(cursor):
    from monitoring.repositories.mariadb_ssh_repository import read_terminal_config, write_personal_roles
    from monitoring.services.ssh_terminal import KeyRecord
    target = dict(dtype="switch", device_id="1")
    current = read_terminal_config(cursor, **target)
    values = dict(roles={"tech": False}, create=lambda: KeyRecord("key1", "pub", "fingerprint"))
    with pytest.raises(ValueError, match="partagés"):
        write_personal_roles(cursor, **target, current=current, values=values)
    assert resolve(cursor).method == "key"
    write_personal_roles(cursor, **target, current=current, values=dict(values, transfer_primary=True))
    after = read_terminal_config(cursor, **target)
    assert after["roles"] == [] and not after["enabled"] and after["host_enabled"]
    assert after["active_key"] == "k" and after["enrollment_key"] == "pub"
    assert resolve(cursor).method == "personal"


def test_personal_transfer_cannot_remove_secondary_grant(cursor):
    from monitoring.repositories.mariadb_ssh_repository import read_terminal_config, write_personal_roles
    cursor.execute("UPDATE ssh_accounts SET credential_slot='access-ssh-secondary'")
    target = dict(dtype="switch", device_id="1")
    current = read_terminal_config(cursor, **target)
    with pytest.raises(ValueError, match="partagés"):
        write_personal_roles(cursor, **target, current=current, values=dict(roles={"tech": False}, transfer_primary=True))
    assert cursor.execute("SELECT * FROM ssh_account_roles").fetchall() == [("a", "tech")]


def test_native_active_grants(cursor):
    from monitoring.repositories.mariadb_ssh_repository import personal_subjects
    cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1','itops-enroll','key1','pub','fingerprint')")
    cursor.execute("INSERT INTO ssh_personal_roles VALUES ('1','tech',0)")
    cursor.execute("INSERT INTO ssh_linux_profiles VALUES ('1','key1','/bin/su')")
    target = dict(dtype="switch", device_id="1")
    assert personal_subjects(cursor, **target) == ["alice"]
    assert resolve(cursor).su_path == "/bin/su" and not resolve(cursor).can_elevate
    cursor.execute("UPDATE auth_users SET is_active=0")
    assert not personal_subjects(cursor, **target)


@pytest.mark.parametrize("os_name", ["Linux", "ProxmoxVE", "Proxmox VE"])
def test_linux_existing_key_elevation_requires_assigned_role(cursor, os_name):
    cursor.execute("""UPDATE auth_role_modules SET permissions_json='["ssh_connect","ssh_elevate"]'
                      WHERE role_code='other'""")
    cursor.execute("UPDATE devices SET dtype='server', subtype=?", (os_name,))
    cursor.execute("UPDATE ssh_hosts SET dtype='server'")

    def allowed():
        return resolve_binding(cursor, subject="alice", dtype="server", device_id="1").can_elevate

    assert not allowed()
    cursor.execute("INSERT INTO ssh_account_roles VALUES ('a','other')")
    assert not allowed()
    cursor.execute("DELETE FROM ssh_account_roles WHERE role_code='tech'")
    assert allowed()
    cursor.execute("UPDATE devices SET subtype='Windows'")
    assert not allowed()
    cursor.execute("UPDATE devices SET subtype=?", (os_name,))
    cursor.execute("UPDATE ssh_accounts SET method='password',active_key=NULL")
    assert not allowed()


def test_managed_keys_follow_effective_privileges(cursor):
    from monitoring.repositories.mariadb_ssh_repository import queue_key_removals, pending_key_removals, personal_key
    from monitoring.services.ssh_personal import login_for

    cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1','itops-enroll','key1','pub','fingerprint')")
    cursor.execute("INSERT INTO ssh_key_managers VALUES ('1','key1','host',1)")
    cursor.execute("INSERT INTO ssh_personal_roles VALUES ('1','tech',1)")
    cursor.execute("""UPDATE auth_role_modules SET permissions_json='["ssh_connect","ssh_elevate"]'
                      WHERE role_code='tech'""")
    user, admin = [login_for("alice", "1", flag) for flag in (False, True)]
    for login in (user, admin):
        cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1',%s,%s,'pub','fp')", (login, login))
    assert resolve(cursor).root_keys and resolve(cursor).can_elevate
    queue_key_removals(cursor)
    assert not pending_key_removals(cursor)
    cursor.execute("UPDATE ssh_personal_roles SET allow_admin=0")
    queue_key_removals(cursor)
    queue_key_removals(cursor)
    assert [row[2] for row in pending_key_removals(cursor)] == [admin]
    assert personal_key(cursor, "1", user, None).reference == user
    with pytest.raises(ValueError):
        personal_key(cursor, "1", admin, None)
    cursor.execute("UPDATE auth_users SET is_active=0")
    queue_key_removals(cursor)
    assert {row[2] for row in pending_key_removals(cursor)} == {admin, user}
    cursor.execute("UPDATE ssh_hosts SET approved_key='other'")
    assert all(row[-1] is None for row in pending_key_removals(cursor))


@pytest.mark.parametrize("operation", ["withdraw", "reinitialize"])
def test_withdrawal_blocks_connections_and_requires_explicit_reset(cursor, operation):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import patch
    from fastapi import HTTPException
    from monitoring.api.app import _stable_version_token, _assert_version_token
    from monitoring.repositories.mariadb_ssh_repository import withdrawal_snapshot, withdrawal_step, read_terminal_config
    from monitoring.services import ssh_withdrawal as service
    from monitoring.services.ssh_broker import SshBroker
    from monitoring.services.ssh_setup import prepare

    target = dict(dtype="switch", device_id="1")
    cursor.execute("INSERT INTO ssh_host_trust VALUES ('1','switch','127.0.0.1',22,'tofu','pinned')")
    def state(t, action=None, check=None):
        if action:
            return withdrawal_step(cursor, t, action, check)
        return withdrawal_snapshot(cursor, **t)

    manager = SimpleNamespace(ssh_withdrawal=state, terminal_config=lambda **kw: read_terminal_config(cursor, **kw))
    pair = dict(login="operator", password="secret")
    devices = SimpleNamespace(get_access_credentials=lambda **kw: pair, _access_slot=lambda *a: "access-ssh")
    broker = SshBroker()

    async def direct(fn, *args):
        return fn(*args)

    def invoke(action=operation, stale=False):
        info = service.preview(state(target), devices, target, _stable_version_token)
        assert "secret" not in repr(info)
        payload = SimpleNamespace(action=action, root_password="", version_token="stale" if stale else info["version_token"])
        with patch.object(asyncio, "to_thread", direct):
            asyncio.run(service.withdraw(manager, devices, target, payload, _stable_version_token, _assert_version_token, broker))

    with pytest.raises(HTTPException):
        invoke(stale=True)
    assert resolve(cursor).method == "key"
    with patch.object(service, "clean_remote", side_effect=TimeoutError), pytest.raises(TimeoutError):
        invoke()
    assert state(target)["config"]["withdrawal"] == "pending"
    with pytest.raises(ValueError, match="Reprendre le retrait SSH"):
        prepare(manager, devices, "alice", target, None, None, None)
    with pytest.raises(PermissionError):
        resolve(cursor)
    with pytest.raises(ValueError):
        invoke("reset")
    with patch.object(service, "clean_remote") as remote, patch.object(service, "clean_vault", side_effect=RuntimeError):
        with pytest.raises(RuntimeError):
            invoke()
        remote.assert_awaited_once()
    assert state(target)["config"]["withdrawal"] == "verified"
    with patch.object(service, "clean_remote") as remote, patch.object(service, "clean_vault"):
        invoke()
        remote.assert_not_awaited()
    result = state(target)
    assert not result["accounts"]
    if operation == "reinitialize":
        assert not result["config"]["withdrawal"] and not result["config"]["account_id"]
        assert result["config"]["reference"] == "pinned"
        return
    assert result["config"]["withdrawal"] == "withdrawn"
    assert result["config"]["reference"] == "pinned"
    with pytest.raises(ValueError, match="Coffre de secrets → Politiques d’accès SSH.*Réautoriser la première connexion.*relancez le terminal"):
        prepare(manager, devices, "alice", target, None, None, None)
    invoke("reset")
    assert not state(target)["config"]["withdrawal"]
    assert not state(target)["config"]["account_id"]
    with patch.object(service, "clean_remote") as remote:
        invoke()
        remote.assert_not_awaited()
        assert pair == dict(login="operator", password="secret")
    assert state(target)["config"]["withdrawal"] == "withdrawn"


def test_withdrawal_keeps_primary_recovery_credentials():
    from types import SimpleNamespace
    from unittest.mock import patch
    from monitoring.services import ssh_withdrawal as service

    target = dict(dtype="server", device_id="1")
    from monitoring.services.device_service import DeviceService
    secondary = "a" * 32
    vault = {"": dict(login="operator", password="recovery"), secondary: dict(login="second", password="other")}
    def save(ssh_account_id="", login="", password="", **kwargs):
        vault[ssh_account_id] = dict(login=login, password=password)

    devices = SimpleNamespace(
        get_access_credentials=lambda ssh_account_id="", **kw: vault[ssh_account_id],
        set_access_credentials=save,
        _access_slot=DeviceService._access_slot)
    state = dict(personal=[], accounts=[
        dict(**target, slot="access-ssh", account_id="main", keys=[dict(id="ref", public_key="public")]),
        dict(**target, slot="access-ssh-" + secondary, account_id=secondary, keys=[])])
    previous = service.credential_snapshot(state, devices, target)
    with patch.object(service, "remove_private_key") as remove:
        service.clean_vault(state, devices, target, previous)
        remove.assert_called_once_with("ref", "1", "operator", "public", account="main")
    assert vault[""] == dict(login="operator", password="recovery")
    assert vault[secondary] == dict(login="", password="")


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


def test_personal_only_host_allows_edits_without_shared_account(cursor):
    from monitoring.repositories.mariadb_ssh_repository import (
        apply_account_change, read_terminal_config, write_personal_roles,
    )

    target = dict(dtype="switch", device_id="1")
    cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1','itops-enroll','key1','pub','fingerprint')")
    apply_account_change(cursor, dict(account_id="a", device_id="1"), dict(action="assign", roles=[]), ["tech"])
    config = read_terminal_config(cursor, **target)
    assert config["host_enabled"] and not config["enabled"]
    values = dict(roles={"tech": False}, create=lambda: pytest.fail("new key"))
    write_personal_roles(cursor, **target, current=config, values=values)
    assert resolve(cursor).method == "personal"
    cursor.execute("UPDATE ssh_hosts SET enabled=0")
    with pytest.raises(ValueError):
        write_personal_roles(cursor, **target, current=read_terminal_config(cursor, **target), values=values)
    with pytest.raises(PermissionError):
        resolve(cursor)


def test_personal_elevation_requires_same_role_and_host_consent(cursor):
    cursor.execute("DELETE FROM ssh_account_roles")
    cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1','itops-enroll','key1','pub','fingerprint')")
    cursor.execute("INSERT INTO ssh_personal_roles VALUES ('1','tech',1)")
    cursor.execute("""UPDATE auth_role_modules SET permissions_json='["ssh_elevate"]' WHERE role_code='other'""")
    assert resolve(cursor).method == "personal" and not resolve(cursor).can_elevate
    cursor.execute("""UPDATE auth_role_modules SET permissions_json='["ssh_connect","ssh_elevate"]'
                      WHERE role_code='tech'""")
    assert resolve(cursor).can_elevate
    cursor.execute("UPDATE ssh_personal_roles SET allow_admin=0")
    assert not resolve(cursor).can_elevate
    cursor.execute("DELETE FROM ssh_personal_roles")
    with pytest.raises(PermissionError):
        resolve(cursor)


def test_role_elevation_changes_only_permitted_personal_sessions(cursor):
    from monitoring.services.ssh_policies import personal_level

    cursor.execute("DELETE FROM ssh_account_roles")
    cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1','itops-enroll','key1','pub','fingerprint')")
    cursor.execute("INSERT INTO ssh_personal_roles VALUES ('1','tech',0)")
    assert not resolve(cursor).can_elevate
    cursor.execute("""UPDATE auth_role_modules SET permissions_json='["ssh_connect","ssh_elevate","ssh_role_admin"]'
                      WHERE role_code='tech'""")
    assert resolve(cursor).can_elevate
    from monitoring.repositories.mariadb_ssh_repository import role_options
    assert role_options(cursor)["role_admin"] == ["tech"]
    cursor.execute("UPDATE ssh_personal_roles SET allow_admin=-1")
    with pytest.raises(PermissionError):
        resolve(cursor)
    cursor.execute("DELETE FROM ssh_personal_roles")
    with pytest.raises(PermissionError):
        resolve(cursor)

    rights = {"ssh_connect", "ssh_elevate", "ssh_role_admin", "ssh_manage_privileges", "credentials_manage"}
    grants = {"tech": rights}
    state = {"inherited": {"tech": "user"}, "pending_roles": []}
    assert personal_level(grants, state, {}) == "admin"
    assert personal_level(grants, state, {}, for_secret=True) == "user"
    assert personal_level({"tech": {"ssh_connect"}, "other": rights}, state, {}) == "user"
    assert personal_level(grants, dict(state, pending_roles=["tech"]), {}) == "deny"
    assert personal_level({**grants, "limited": {"ssh_connect"}}, state, {"limited": "user"}) == "user"


def test_policy_inheritance_exceptions_and_shared_fallback(cursor):
    from monitoring.repositories.mariadb_ssh_repository import policy_inventory, read_terminal_config

    rule = dict(name="Tech", role="tech", level="user", dtype="switch", os="Linux",
                site="Est", vlan="7", group="Lab", id="", action="save")
    with pytest.raises(ValueError):
        policy_inventory(cursor, lambda _: dict(rule, level="admin"))
    with pytest.raises(ValueError):
        policy_inventory(cursor, lambda _: dict(rule, dtype="", os="", site="", vlan="", group=""))
    policy_inventory(cursor, lambda _: rule)
    assert resolve(cursor).method == "key"
    cursor.execute("UPDATE devices SET custom_data=%s", ('{"site":"Est","vlan":7,"groupe":"Lab"}',))
    state = policy_inventory(cursor)
    assert state["devices"][0]["inherited"] == {"tech": "user"}
    with pytest.raises(PermissionError):
        resolve(cursor)
    cursor.execute("INSERT INTO ssh_personal_keys VALUES ('1','itops-enroll','key1','pub','fingerprint')")
    with pytest.raises(PermissionError):
        resolve(cursor)
    from monitoring.repositories.mariadb_ssh_repository import write_personal_roles
    cfg = read_terminal_config(cursor, dtype="switch", device_id="1")
    assert cfg["pending_roles"] == ["tech"]
    write_personal_roles(cursor, dtype="switch", device_id="1", current=cfg, values={"roles": {}})
    assert resolve(cursor).method == "personal"
    cursor.execute("""UPDATE auth_role_modules SET permissions_json='["ssh_connect","ssh_elevate"]'
                      WHERE role_code='tech'""")
    policy_inventory(cursor, lambda _: dict(rule, id=state["rules"][0]["id"], level="admin"))
    assert resolve(cursor).can_elevate
    policy_inventory(cursor, lambda _: rule)
    assert not resolve(cursor).can_elevate
    policy_inventory(cursor, lambda _: dict(rule, level="deny"))
    with pytest.raises(PermissionError):
        resolve(cursor)
    cursor.execute("INSERT INTO ssh_personal_roles VALUES ('1','tech',0)")
    assert resolve(cursor).method == "personal"
    cfg = read_terminal_config(cursor, dtype="switch", device_id="1")
    write_personal_roles(cursor, dtype="switch", device_id="1", current=cfg,
                         values={"roles": {}, "denied_roles": ["tech"]})
    cfg = read_terminal_config(cursor, dtype="switch", device_id="1")
    assert cfg["denied_roles"] == ["tech"] and not cfg["personal_roles"]
    for row in policy_inventory(cursor)["rules"]:
        policy_inventory(cursor, lambda _: dict(row, action="delete"))
    with pytest.raises(PermissionError):
        resolve(cursor)
    cursor.execute("DELETE FROM ssh_personal_roles")
    assert resolve(cursor).method == "key"
