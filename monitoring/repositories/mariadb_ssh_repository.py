"""SSH inventory bindings. Secrets remain in SettingsSecretsStore."""
import json
import re
from dataclasses import dataclass, replace
from uuid import uuid4

from monitoring.services.ssh_policies import FIELDS, scope, inherited, exceptions, validate_rule, personal_level, is_linux_server

from monitoring.services.module_permissions import decode_module_permissions


def ensure_ssh_schema(cursor):
    # DeviceRepository rewrites devices in bulk. Never cascade that operation.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_host_trust (
            device_id VARCHAR(191) PRIMARY KEY,
            dtype VARCHAR(64) NOT NULL,
            address VARCHAR(191) NOT NULL,
            port SMALLINT UNSIGNED NOT NULL,
            trust_mode VARCHAR(16) NOT NULL DEFAULT 'trusted',
            trusted_sha256 VARCHAR(64) NOT NULL DEFAULT ''
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_hosts (
            device_id VARCHAR(191) PRIMARY KEY,
            dtype VARCHAR(64) NOT NULL,
            address VARCHAR(191) NOT NULL,
            port SMALLINT UNSIGNED NOT NULL DEFAULT 22,
            approved_key TEXT NOT NULL,
            concurrent_policy VARCHAR(16) NOT NULL DEFAULT 'confirm',
            enabled TINYINT NOT NULL DEFAULT 0
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_accounts (
            account_id CHAR(32) PRIMARY KEY,
            device_id VARCHAR(191) NOT NULL,
            credential_slot VARCHAR(80) NOT NULL,
            method VARCHAR(16) NOT NULL,
            active_key CHAR(32) NULL,
            enabled TINYINT NOT NULL DEFAULT 0,
            UNIQUE (device_id, credential_slot),
            FOREIGN KEY (device_id) REFERENCES ssh_hosts(device_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_account_keys (
            key_id CHAR(32) PRIMARY KEY,
            account_id CHAR(32) NOT NULL,
            public_key TEXT NOT NULL,
            fingerprint VARCHAR(128) NOT NULL,
            state VARCHAR(24) NOT NULL DEFAULT 'pending',
            renewal_days INT UNSIGNED NOT NULL DEFAULT 365,
            verified_at DATETIME NULL,
            FOREIGN KEY (account_id) REFERENCES ssh_accounts(account_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_personal_keys (
            device_id VARCHAR(191) NOT NULL,
            login VARCHAR(32) NOT NULL,
            key_id CHAR(32) NOT NULL UNIQUE,
            public_key TEXT NOT NULL,
            fingerprint VARCHAR(128) NOT NULL,
            PRIMARY KEY (device_id,login),
            FOREIGN KEY (device_id) REFERENCES ssh_hosts(device_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_linux_profiles (
            device_id VARCHAR(191) PRIMARY KEY,
            key_id CHAR(32) NOT NULL,
            su_path VARCHAR(16) NOT NULL,
            FOREIGN KEY (device_id) REFERENCES ssh_hosts(device_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_key_managers (
            device_id VARCHAR(191) PRIMARY KEY,
            key_id CHAR(32) NOT NULL,
            host_key TEXT NOT NULL,
            root_keys TINYINT NOT NULL,
            FOREIGN KEY (device_id) REFERENCES ssh_hosts(device_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_key_removals (
            key_id CHAR(32) PRIMARY KEY,
            device_id VARCHAR(191) NOT NULL,
            login VARCHAR(32) NOT NULL,
            public_key TEXT NOT NULL,
            vault_done TINYINT NOT NULL DEFAULT 0,
            UNIQUE (device_id,login)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ssh_withdrawals (
            device_id VARCHAR(191) PRIMARY KEY,
            phase VARCHAR(16) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    # Restored databases may predate a change to the server's default collation.
    cursor.execute("""SELECT COLLATION_NAME FROM information_schema.COLUMNS
                      WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='auth_roles' AND COLUMN_NAME='code'""")
    role_collation = cursor.fetchone()[0]
    if not re.fullmatch(r"utf8mb4_[a-zA-Z0-9_]+", role_collation):
        raise ValueError("Collation incompatible pour auth_roles.code")
    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS ssh_policy_scopes (
            device_id VARCHAR(191) PRIMARY KEY,
            scope_json TEXT NOT NULL,
            FOREIGN KEY (device_id) REFERENCES ssh_hosts(device_id) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS ssh_access_policies (
            id CHAR(32) PRIMARY KEY,
            label VARCHAR(100) NOT NULL,
            role_code VARCHAR(64) COLLATE {role_collation} NOT NULL,
            access_level VARCHAR(8) NOT NULL,
            dtype VARCHAR(64) NOT NULL,
            subtype VARCHAR(191) NOT NULL,
            site VARCHAR(191) NOT NULL,
            vlan VARCHAR(191) NOT NULL,
            group_name VARCHAR(191) NOT NULL,
            FOREIGN KEY (role_code) REFERENCES auth_roles(code) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS ssh_personal_roles (
            device_id VARCHAR(191) NOT NULL,
            role_code VARCHAR(64) COLLATE {role_collation} NOT NULL,
            allow_admin TINYINT NOT NULL DEFAULT 0,
            PRIMARY KEY (device_id,role_code),
            FOREIGN KEY (device_id) REFERENCES ssh_hosts(device_id),
            FOREIGN KEY (role_code) REFERENCES auth_roles(code) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS ssh_account_roles (
            account_id CHAR(32) NOT NULL,
            role_code VARCHAR(64) COLLATE {role_collation} NOT NULL,
            PRIMARY KEY (account_id, role_code),
            FOREIGN KEY (account_id) REFERENCES ssh_accounts(account_id) ON DELETE CASCADE,
            FOREIGN KEY (role_code) REFERENCES auth_roles(code) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


@dataclass(frozen=True)
class ConnectionBinding:
    account_id: str
    slot: str
    address: str
    port: int
    host_key: str
    policy: str
    method: str
    key_id: str | None
    public_key: str | None
    fingerprint: str | None
    can_elevate: bool = False
    elevated: bool = False
    su_path: str = ""
    root_keys: bool = False


def read_rules(cursor, suffix=""):
    cursor.execute("""SELECT id,label,role_code,access_level,dtype,subtype,site,vlan,group_name
                      FROM ssh_access_policies ORDER BY id""" + suffix)
    return [dict(zip(("id", "name", "role", "level", *FIELDS), row, strict=True))
            for row in cursor.fetchall()]


def role_options(cursor, suffix=""):
    cursor.execute("""SELECT role_code, permissions_json FROM auth_role_modules
                      WHERE module_code='network_equipment' ORDER BY role_code""" + suffix)
    permissions = {role: decode_module_permissions(raw) for role, raw in cursor.fetchall()}
    eligible = [role for role, grants in permissions.items() if "ssh_connect" in grants]
    elevated = [role for role in eligible if "ssh_elevate" in permissions[role]]
    return dict(eligible_roles=eligible, admin_eligible=elevated,
                role_admin=[role for role in elevated if "ssh_role_admin" in permissions[role]])


def approve_scope(cursor, device_id, target):
    cursor.execute("DELETE FROM ssh_policy_scopes WHERE device_id=%s", (device_id,))
    cursor.execute("INSERT INTO ssh_policy_scopes VALUES (%s,%s)", (device_id, json.dumps(target)))


def policy_status(rules, target, saved):
    proposed = inherited(rules, target)
    approved = inherited(rules, json.loads(saved)) if saved else {}
    pending = sorted(role for role in approved.keys() | proposed.keys() if approved.get(role) != proposed.get(role))
    return dict(inherited=proposed, pending_roles=pending)


def device_status(cursor, device_id, target, suffix=""):
    rules = read_rules(cursor, suffix)
    cursor.execute("SELECT scope_json FROM ssh_policy_scopes WHERE device_id=%s" + suffix, (device_id,))
    return policy_status(rules, target, (cursor.fetchone() or [None])[0])


def policy_inventory(cursor, update=None, *, enrollment_only=False):
    if update:
        cursor.execute("SELECT code FROM auth_modules WHERE code='network_equipment' FOR UPDATE")
        if not cursor.fetchone():
            raise PermissionError
    suffix = " FOR UPDATE" if update else ""
    rules = read_rules(cursor, suffix)
    state = dict(rules=rules)
    if not enrollment_only:
        state.update(role_options(cursor, suffix))
    cursor.execute("SELECT device_id,role_code,allow_admin FROM ssh_personal_roles ORDER BY device_id,role_code")
    overrides = {}
    for device_id, role, level in cursor.fetchall():
        overrides.setdefault(device_id, {}).update(exceptions([(role, level)]))
    cursor.execute("""SELECT d.id,d.name,d.ip,d.dtype,d.subtype,d.custom_data,h.enabled,h.approved_key,k.login,h.device_id,s.scope_json,
                             a.method,a.enabled,ak.state,ak.verified_at,p.su_path
                      FROM devices d LEFT JOIN ssh_hosts h ON h.device_id=CAST(d.id AS BINARY)
                      AND h.dtype=CAST(d.dtype AS BINARY) AND h.address=CAST(d.ip AS BINARY)
                      LEFT JOIN ssh_personal_keys k ON k.device_id=h.device_id AND k.login='itops-enroll'
                      LEFT JOIN ssh_policy_scopes s ON s.device_id=h.device_id
                      LEFT JOIN ssh_accounts a ON a.device_id=h.device_id AND a.credential_slot='access-ssh'
                      LEFT JOIN ssh_account_keys ak ON ak.account_id=a.account_id AND ak.key_id=a.active_key
                      LEFT JOIN ssh_linux_profiles p ON p.device_id=h.device_id AND p.key_id=k.key_id
                      WHERE (%s=0 OR k.login IS NOT NULL)
                      ORDER BY d.id""", (int(enrollment_only),))
    device_rows = cursor.fetchall()
    cursor.execute("SELECT device_id,phase FROM ssh_withdrawals")
    withdrawals = dict(cursor.fetchall())
    cursor.execute("SELECT device_id,dtype,address FROM ssh_host_trust WHERE trusted_sha256<>''")
    trusted = set(cursor.fetchall())
    cursor.execute("SELECT device_id,root_keys FROM ssh_key_managers")
    managers = dict(cursor.fetchall())
    cursor.execute("""SELECT m.device_id FROM ssh_key_managers m
                      JOIN ssh_hosts h ON h.device_id=m.device_id AND h.approved_key=m.host_key
                      JOIN ssh_personal_keys k ON k.device_id=m.device_id
                        AND k.login='itops-enroll' AND k.key_id=m.key_id
                      WHERE m.root_keys=0 AND EXISTS (
                          SELECT 1 FROM ssh_personal_keys c
                          WHERE c.device_id=m.device_id AND c.login LIKE 'ic-%'
                      )""")
    prepared = {row[0] for row in cursor.fetchall()}
    cursor.execute("SELECT device_id,COUNT(*) FROM ssh_key_removals GROUP BY device_id")
    removals = dict(cursor.fetchall())
    devices = []
    baseline = []
    for ident, name, ip, dtype, subtype, raw, enabled, approved, login, host, saved, method, active, key_state, verified, su in device_rows:
        target = scope(dtype, subtype, raw)
        if update and host and not saved and not rules:
            # First policy, confirmed against the complete inventory version.
            baseline.append((ident, target))
        devices.append(dict(id=ident, name=name, ip=ip, **target, enabled=bool(enabled and approved),
                            primary_method=method or "", primary_enabled=bool(active),
                            verified_key=bool(method == "key" and key_state == "active" and verified),
                            linux_server=is_linux_server(dtype, subtype), native_su=bool(su),
                            configured=bool(host), pinned_only=not host and (ident, dtype, ip) in trusted,
                            withdrawal=withdrawals.get(ident, ""),
                            collection_prepared=bool(enabled and approved and login and not su and ident in prepared),
                            enrollment=bool(login), managed_keys=ident in managers, root_keys=bool(managers.get(ident)),
                            removals=removals.get(ident, 0), **policy_status(rules, target, saved),
                            overrides=overrides.get(ident, {})))
    state["devices"] = devices
    if update:
        change = update(state)
        ident = change["id"]
        if ident and not any(rule["id"] == ident for rule in rules):
            raise ValueError("Politique introuvable.")
        if change["action"] == "delete":
            if not ident:
                raise ValueError("Sélectionnez une politique.")
            cursor.execute("DELETE FROM ssh_access_policies WHERE id=%s", (ident,))
        else:
            validate_rule(change, state["eligible_roles"], state["admin_eligible"])
            for device_id, target in baseline:
                approve_scope(cursor, device_id, target)
            values = tuple(change[key].strip() for key in ("name", "role", "level", *FIELDS))
            if ident:
                cursor.execute("""UPDATE ssh_access_policies SET label=%s,role_code=%s,access_level=%s,
                                  dtype=%s,subtype=%s,site=%s,vlan=%s,group_name=%s WHERE id=%s""",
                               (*values, ident))
            else:
                cursor.execute("INSERT INTO ssh_access_policies VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                               (uuid4().hex, *values))
    return state


def active_ssh_grants(cursor):
    cursor.execute("""SELECT u.subject,ur.role_code,rm.permissions_json FROM auth_user_roles ur
                      JOIN auth_users u ON u.subject=ur.subject AND u.is_active=1
                      JOIN auth_role_modules rm ON rm.role_code=ur.role_code AND rm.module_code='network_equipment'
                      JOIN auth_modules m ON m.code=rm.module_code AND m.is_active=1""")
    grants = {}
    for subject, role, raw in cursor.fetchall():
        grants.setdefault(subject, {})[role] = decode_module_permissions(raw)
    return grants


def personal_subjects(cursor, *, dtype, device_id, with_levels=False, grants=None):
    cursor.execute("SELECT dtype,subtype,custom_data FROM devices WHERE id=%s AND dtype=%s", (device_id, dtype))
    device = cursor.fetchone()
    if not device:
        raise PermissionError
    status = device_status(cursor, device_id, scope(*device))
    cursor.execute("SELECT role_code,allow_admin FROM ssh_personal_roles WHERE device_id=%s", (device_id,))
    overrides = exceptions(cursor.fetchall())
    if grants is None:
        grants = active_ssh_grants(cursor)
    levels = {user: level for user, roles in grants.items()
              if (level := personal_level(roles, status, overrides)) in {"admin", "user"}}
    return levels if with_levels else sorted(levels)


def resolve_binding(cursor, *, subject, dtype, device_id):
    """Require the same active role to grant both SSH and the selected account."""
    cursor.execute("""SELECT ur.role_code,rm.permissions_json FROM auth_user_roles ur
                      JOIN auth_users u ON u.subject=ur.subject AND u.is_active=1
                      JOIN auth_role_modules rm ON rm.role_code=ur.role_code AND rm.module_code='network_equipment'
                      JOIN auth_modules m ON m.code=rm.module_code AND m.is_active=1 WHERE u.subject=%s""",
                   (subject,))
    grants = {role: decode_module_permissions(raw) for role, raw in cursor.fetchall()}
    cursor.execute("SELECT dtype,subtype,custom_data FROM devices WHERE id=%s AND dtype=%s", (device_id, dtype))
    device = cursor.fetchone()
    if not device:
        raise PermissionError
    status = device_status(cursor, device_id, scope(*device))
    cursor.execute("SELECT role_code,allow_admin FROM ssh_personal_roles WHERE device_id=%s", (device_id,))
    level = personal_level(grants, status, exceptions(cursor.fetchall()))
    if level == "deny":
        raise PermissionError
    if level:
        cursor.execute("""
            SELECT h.address,h.port,h.approved_key,h.concurrent_policy,k.key_id,k.public_key,k.fingerprint,p.su_path,m.root_keys,m.host_key
            FROM ssh_hosts h JOIN devices d ON h.device_id=CAST(d.id AS BINARY)
                 AND h.dtype=CAST(d.dtype AS BINARY) AND h.address=CAST(d.ip AS BINARY)
            JOIN ssh_personal_keys k ON k.device_id=h.device_id AND k.login='itops-enroll'
            LEFT JOIN ssh_key_managers m ON m.device_id=h.device_id AND m.key_id=k.key_id
            LEFT JOIN ssh_linux_profiles p ON p.device_id=h.device_id AND p.key_id=k.key_id
            WHERE h.enabled=1 AND d.dtype=%s AND d.id=%s
        """, (dtype, device_id))
        personal = cursor.fetchone()
        if not personal:
            raise PermissionError
        address, port, host_key, policy, key_id, public_key, fingerprint, su_path, root_keys, managed_host = personal
        if managed_host is not None and managed_host != host_key:
            raise PermissionError
        if su_path not in (None, '/usr/bin/su', '/bin/su'):
            raise PermissionError
        elevate = level == "admin"
        if not host_key or not address or policy not in {"allow", "confirm", "deny"}:
            raise PermissionError
        return ConnectionBinding("itops-enroll", "personal", address, port, host_key, policy,
                                 "personal", key_id, public_key, fingerprint, can_elevate=elevate, su_path=su_path or "",
                                 root_keys=bool(root_keys))
    cursor.execute("""
        SELECT DISTINCT a.account_id, a.credential_slot, h.address, h.port, h.approved_key,
               h.concurrent_policy, a.method, k.key_id, k.public_key, k.fingerprint,
               rm.permissions_json
        FROM devices d
        JOIN ssh_hosts h ON h.device_id=CAST(d.id AS BINARY) AND h.dtype=CAST(d.dtype AS BINARY) AND h.address=CAST(d.ip AS BINARY)
        JOIN ssh_accounts a ON a.device_id=h.device_id
        JOIN ssh_account_roles ar ON ar.account_id=a.account_id
        JOIN auth_user_roles ur ON ur.role_code=ar.role_code
        JOIN auth_users u ON u.subject=ur.subject
        JOIN auth_role_modules rm ON rm.role_code=ar.role_code
        JOIN auth_modules m ON m.code=rm.module_code
        LEFT JOIN ssh_account_keys k ON k.key_id=a.active_key AND k.account_id=a.account_id
            AND k.state='active' AND k.verified_at IS NOT NULL
        WHERE u.subject=%s AND u.is_active=1 AND m.code='network_equipment' AND m.is_active=1
          AND d.dtype=%s AND d.id=%s AND h.enabled=1 AND a.enabled=1
    """, (subject, dtype, device_id))
    assigned = [(ConnectionBinding(*row[:-1]), decode_module_permissions(row[-1]))
                for row in cursor.fetchall()]
    applicable = [(item, rights) for item, rights in assigned if "ssh_connect" in rights]
    bindings = {item for item, _ in applicable}
    if len(bindings) != 1:
        raise PermissionError("Accès SSH absent ou ambigu")
    binding = bindings.pop()
    if not (binding.host_key.strip() and binding.address.strip() and 1 <= binding.port <= 65535
            and binding.policy in {"allow", "confirm", "deny"}
            and (binding.method == "password" or
                 (binding.method == "key" and binding.key_id and binding.public_key and binding.fingerprint))):
        raise PermissionError("Configuration SSH à vérifier")
    # A shared login can request interactive Linux authentication only.
    # No rights from another role or privileged provisioning credentials are used.
    if (binding.method == "key" and is_linux_server(dtype, device[1])
            and all("ssh_elevate" in rights for _, rights in applicable)):
        return replace(binding, can_elevate=True)
    return binding


def read_terminal_config(cursor, *, dtype, device_id, lock=False, withdrawing=False):
    """Lock the inventory row even on first creation to serialize concurrent edits."""
    suffix = " FOR UPDATE" if lock else ""
    cursor.execute("SELECT ip,dtype,subtype,custom_data FROM devices WHERE id=%s AND dtype=%s" + suffix, (device_id, dtype))
    device = cursor.fetchone()
    if not device:
        raise ValueError("Équipement introuvable")
    cursor.execute("""
        SELECT h.dtype, h.address, h.port, h.approved_key, h.concurrent_policy,
               h.enabled, a.account_id, a.method, a.enabled, a.active_key
        FROM ssh_hosts h LEFT JOIN ssh_accounts a
          ON a.device_id=h.device_id AND a.credential_slot='access-ssh'
        WHERE h.device_id=%s
    """ + suffix, (device_id,))
    row = cursor.fetchone()
    if row and (row[0] != dtype or row[1] != device[0]):
        raise ValueError("Identité de l’équipement modifiée. Revalidation nécessaire.")
    config = dict(address=device[0], port=22, approved_key="", policy="confirm",
                  enabled=False, host_enabled=False, account_id=None, method="password", active_key=None, roles=[])
    if row:
        config.update(port=row[2], approved_key=row[3], policy=row[4], host_enabled=bool(row[5]),
                      enabled=bool(row[5] and row[8]),
                      account_id=row[6], method=row[7] or "password", active_key=row[9])
        cursor.execute("SELECT role_code FROM ssh_account_roles WHERE account_id=%s ORDER BY role_code" + suffix,
                       (row[6],))
        config["roles"] = [value[0] for value in cursor.fetchall()]
    cursor.execute("SELECT phase FROM ssh_withdrawals WHERE device_id=%s" + suffix, (device_id,))
    config["withdrawal"] = (cursor.fetchone() or [""])[0]
    if lock and config["withdrawal"] and not withdrawing:
        raise ValueError("Accès SSH retiré ou retrait en cours. Consultez les politiques SSH.")
    config.update(role_options(cursor, suffix))
    cursor.execute("""SELECT dtype,address,port,trust_mode,trusted_sha256
                      FROM ssh_host_trust WHERE device_id=%s""" + suffix, (device_id,))
    trust = cursor.fetchone()
    if trust and trust[:3] != (dtype, config["address"], config["port"]):
        raise ValueError("La cible SSH a change. Verifiez son identite.")
    config.update(trust_configured=bool(trust), trust_mode=trust[3] if trust else "trusted",
                  reference=trust[4] if trust else "")
    cursor.execute("SELECT role_code,allow_admin FROM ssh_personal_roles WHERE device_id=%s ORDER BY role_code"
                   + suffix, (device_id,))
    overrides = exceptions(cursor.fetchall())
    config["personal_roles"] = {role: mode == "admin" for role, mode in overrides.items() if mode != "deny"}
    config["denied_roles"] = [role for role, mode in overrides.items() if mode == "deny"]
    config["scope"] = scope(*device[1:])
    config.update(device_status(cursor, device_id, config["scope"], suffix))
    cursor.execute("SELECT public_key FROM ssh_personal_keys WHERE device_id=%s AND login='itops-enroll'"
                   + suffix, (device_id,))
    enrollment = cursor.fetchone()
    config["enrollment_key"] = enrollment[0] if enrollment else ""
    return config


def write_host_trust(cursor, *, dtype, device_id, current, values):
    cursor.execute("""
        INSERT INTO ssh_host_trust(device_id,dtype,address,port,trust_mode,trusted_sha256)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE trust_mode=VALUES(trust_mode),trusted_sha256=VALUES(trusted_sha256)
    """, (device_id, dtype, current["address"], current["port"], values["mode"], values["reference"]))


def write_terminal_config(cursor, *, dtype, device_id, current, values):
    from monitoring.services.ssh_trust import verify_identity
    import asyncssh

    if current["approved_key"] or current["reference"] or current["trust_mode"] != "trusted":
        if values["port"] != current["port"] or not values["approved_key"]:
            raise ValueError("La cible SSH ne peut pas etre remplacee.")
        verify_identity(current, asyncssh.import_public_key(values["approved_key"]).get_fingerprint())
    cursor.execute("SELECT account_id FROM ssh_accounts WHERE device_id=%s FOR UPDATE", (device_id,))
    other_accounts = any(row[0] != current["account_id"] for row in cursor.fetchall())
    if (other_accounts or current["active_key"]) and (
        current["approved_key"] != values["approved_key"] or current["port"] != values["port"]
    ):
        raise ValueError("Configuration multi-compte ou par clé à gérer séparément.")
    if current["method"] == "key" and not current["active_key"] and values["enabled"]:
        raise ValueError("Cle revoquee.")
    if set(values["roles"]).intersection(current["personal_roles"]):
        raise ValueError("Un rôle nominatif ne peut pas utiliser le compte partagé.")
    if not set(values["roles"]).issubset(current["eligible_roles"]):
        raise ValueError("Rôle sans droit de connexion SSH.")
    if other_accounts:
        cursor.execute("""SELECT r.role_code FROM ssh_account_roles r
                          JOIN ssh_accounts a ON a.account_id=r.account_id
                          WHERE a.device_id=%s AND a.credential_slot<>'access-ssh' FOR UPDATE""", (device_id,))
        if set(values["roles"]).intersection(role for role, in cursor.fetchall()):
            raise ValueError("Un autre compte utilise deja ce role.")
    account_id = current["account_id"] or uuid4().hex
    cursor.execute("""
        INSERT INTO ssh_hosts (device_id,dtype,address,port,approved_key,concurrent_policy,enabled)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE port=VALUES(port), approved_key=VALUES(approved_key),
            concurrent_policy=VALUES(concurrent_policy), enabled=VALUES(enabled)
    """, (device_id, dtype, current["address"], values["port"], values["approved_key"],
          values["policy"], int(values["enabled"])))
    if not current["account_id"]:
        approve_scope(cursor, device_id, current["scope"])
    if current["trust_configured"] and current["port"] != values["port"]:
        # Only an unpinned reference mode can reach this branch.
        cursor.execute("UPDATE ssh_host_trust SET port=%s WHERE device_id=%s", (values["port"], device_id))
    if values.get("personal_only"):
        if current["account_id"] or current["approved_key"] or values["roles"]:
            raise PermissionError
        return
    if current["account_id"]:
        cursor.execute("UPDATE ssh_accounts SET enabled=%s WHERE account_id=%s",
                       (int(values["enabled"]), account_id))
    else:
        cursor.execute("""
            INSERT INTO ssh_accounts (account_id,device_id,credential_slot,method,enabled)
            VALUES (%s,%s,'access-ssh','password',%s)
        """, (account_id, device_id, int(values["enabled"])))
    cursor.execute("DELETE FROM ssh_account_roles WHERE account_id=%s", (account_id,))
    if values["roles"]:
        cursor.executemany("INSERT INTO ssh_account_roles (account_id,role_code) VALUES (%s,%s)",
                           [(account_id, role) for role in sorted(set(values["roles"]))])


def account_inventory(cursor, dtype=None, device_id=None, *, lock=False):
    where = " WHERE h.dtype=%s AND h.device_id=%s" if device_id else ""
    suffix = " FOR UPDATE" if lock else ""
    args = (dtype, device_id) if device_id else ()
    cursor.execute("""
        SELECT h.dtype,h.device_id,d.name,h.address,h.port,h.approved_key,h.enabled,
               a.account_id,a.credential_slot,a.method,a.enabled,a.active_key,
               k.key_id,k.public_key,k.fingerprint,k.state,k.renewal_days,k.verified_at,d.subtype,w.phase
        FROM ssh_hosts h JOIN devices d ON d.id=CAST(h.device_id AS BINARY) AND d.dtype=CAST(h.dtype AS BINARY) AND d.ip=CAST(h.address AS BINARY)
        JOIN ssh_accounts a ON a.device_id=h.device_id
        LEFT JOIN ssh_account_keys k ON k.account_id=a.account_id
        LEFT JOIN ssh_withdrawals w ON w.device_id=h.device_id
    """ + where + " ORDER BY h.device_id,a.account_id,k.key_id" + suffix, args)
    accounts = {}
    for row in cursor.fetchall():
        account = accounts.setdefault(row[7], dict(
            dtype=row[0], device_id=row[1], name=row[2], address=row[3], port=row[4], host_key=row[5],
            host_enabled=bool(row[6]), account_id=row[7], slot=row[8], method=row[9],
            enabled=bool(row[10]), active_key=row[11], keys=[], roles=[],
            withdrawal=row[19] or "", linux_server=is_linux_server(row[0], row[18])))
        if row[12]:
            account["keys"].append(dict(id=row[12], public_key=row[13], fingerprint=row[14],
                                        state=row[15], days=row[16], verified=str(row[17] or "")))
    cursor.execute("""
        SELECT r.account_id,r.role_code FROM ssh_account_roles r
        JOIN ssh_accounts a ON a.account_id=r.account_id JOIN ssh_hosts h ON h.device_id=a.device_id
    """ + where + " ORDER BY r.account_id,r.role_code" + suffix, args)
    for account_id, role in cursor.fetchall():
        if account_id in accounts:
            accounts[account_id]["roles"].append(role)
    return list(accounts.values())


def apply_account_change(cursor, account, change, eligible):
    action = change["action"]
    aid = account["account_id"]
    if action in ("add", "assign"):
        roles = set(change["roles"])
        cursor.execute("SELECT role_code FROM ssh_personal_roles WHERE device_id=%s FOR UPDATE",
                       (account["device_id"],))
        if roles.intersection(r[0] for r in cursor.fetchall()):
            raise ValueError("Un rôle nominatif ne peut pas utiliser un compte partagé.")
        if not roles.issubset(eligible):
            raise ValueError("Rôle SSH non autorisé.")
        if action == "add":
            aid = change["new_id"]
            cursor.execute("""
                INSERT INTO ssh_accounts(account_id,device_id,credential_slot,method,enabled)
                VALUES (%s,%s,%s,'password',%s)
            """, (aid, account["device_id"], "access-ssh-" + aid, int(bool(roles))))
        else:
            if roles and account["method"] == "key" and not account["active_key"]:
                raise ValueError("Testez une nouvelle clé avant de réactiver ce compte.")
            cursor.execute("UPDATE ssh_accounts SET enabled=%s WHERE account_id=%s", (int(bool(roles)), aid))
            cursor.execute("DELETE FROM ssh_account_roles WHERE account_id=%s", (aid,))
        if roles:
            cursor.executemany("INSERT INTO ssh_account_roles(account_id,role_code) VALUES (%s,%s)",
                               [(aid, role) for role in sorted(roles)])
    elif action == "generate":
        key = change["record"]
        cursor.execute("""
            INSERT INTO ssh_account_keys(key_id,account_id,public_key,fingerprint,renewal_days)
            VALUES (%s,%s,%s,%s,%s)
        """, (key.reference, aid, key.public_key, key.fingerprint, change["days"]))
    elif action == "activate":
        cursor.execute("UPDATE ssh_account_keys SET state='retired' WHERE account_id=%s AND state='active'", (aid,))
        cursor.execute("""UPDATE ssh_account_keys SET state='active', verified_at=UTC_TIMESTAMP()
                          WHERE key_id=%s AND account_id=%s AND state='pending'""", (change["key_id"], aid))
        if cursor.rowcount != 1:
            raise ValueError("Clé en attente introuvable.")
        cursor.execute("""UPDATE ssh_accounts SET method='key', active_key=%s, enabled=%s
                          WHERE account_id=%s""", (change["key_id"], int(bool(account["roles"])), aid))
    elif action == "check_removed":
        cursor.execute("""UPDATE ssh_account_keys SET state='removed'
                          WHERE account_id=%s AND key_id=%s AND state='retired'""", (aid, change["key_id"]))
        if cursor.rowcount != 1:
            raise ValueError("Retrait impossible.")
    elif action == "revoke":
        cursor.execute("UPDATE ssh_account_keys SET state='revoked' WHERE account_id=%s AND key_id=%s",
                       (aid, change["key_id"]))
        cursor.execute("""UPDATE ssh_accounts SET enabled=0,active_key=NULL
                          WHERE account_id=%s AND active_key=%s""", (aid, change["key_id"]))
    else:
        raise ValueError("Action SSH inconnue.")


def withdrawal_snapshot(cursor, *, dtype, device_id, lock=False):
    config = read_terminal_config(cursor, dtype=dtype, device_id=device_id, lock=lock, withdrawing=True)
    suffix = " FOR UPDATE" if lock else ""
    rows = account_inventory(cursor, dtype, device_id, lock=lock)
    cursor.execute("""SELECT login,key_id,public_key FROM ssh_personal_keys WHERE device_id=%s
                      ORDER BY login""" + suffix, (device_id,))
    keys = list(cursor.fetchall())
    cursor.execute("""SELECT login,key_id,public_key FROM ssh_key_removals WHERE device_id=%s
                      ORDER BY login""" + suffix, (device_id,))
    keys.extend(cursor.fetchall())
    cursor.execute("SELECT root_keys,host_key FROM ssh_key_managers WHERE device_id=%s" + suffix, (device_id,))
    managed = cursor.fetchone()
    if managed and managed[1] != config["approved_key"]:
        raise ValueError("L’identité de l’hôte géré a changé.")
    cursor.execute("SELECT su_path FROM ssh_linux_profiles WHERE device_id=%s" + suffix, (device_id,))
    su = cursor.fetchone()
    return dict(config=config, accounts=rows, personal=keys, root_keys=bool(managed and managed[0]),
                su_path=su[0] if su else "")


def withdrawal_step(cursor, target, action, check):
    state = withdrawal_snapshot(cursor, **target, lock=True)
    check(state)
    ident = target["device_id"]
    cfg = state["config"]
    phase = cfg["withdrawal"]
    if action == "reset" and phase == "withdrawn":
        cursor.execute("DELETE FROM ssh_withdrawals WHERE device_id=%s", (ident,))
        return
    if action == "start" and not phase and not cfg["approved_key"] and cfg["reference"]:
        if state["accounts"] or state["personal"]:
            raise ValueError("Clés encore présentes sans hôte validé.")
        cursor.execute("INSERT INTO ssh_withdrawals(device_id,phase) VALUES (%s,'verified')", (ident,))
        return
    if action == "start" and not phase and cfg["approved_key"]:
        cursor.execute("INSERT INTO ssh_withdrawals(device_id,phase) VALUES (%s,'pending')", (ident,))
        cursor.execute("UPDATE ssh_hosts SET enabled=0 WHERE device_id=%s", (ident,))
        return
    if action == "verified" and phase == "pending":
        cursor.execute("UPDATE ssh_withdrawals SET phase='verified' WHERE device_id=%s", (ident,))
        return
    if action not in ("finish", "reinitialize") or phase != "verified":
        raise ValueError("État du retrait SSH modifié. Actualisez le coffre.")
    if cfg["approved_key"] and not cfg["reference"]:
        import asyncssh
        pin = asyncssh.import_public_key(cfg["approved_key"]).get_fingerprint()
        write_host_trust(cursor, **target, current=cfg, values=dict(mode=cfg["trust_mode"], reference=pin))
    for account in state["accounts"]:
        cursor.execute("DELETE FROM ssh_account_keys WHERE account_id=%s", (account["account_id"],))
    for table in ("ssh_accounts", "ssh_personal_roles", "ssh_personal_keys", "ssh_linux_profiles",
                  "ssh_key_managers", "ssh_key_removals", "ssh_hosts"):
        cursor.execute("DELETE FROM " + table + " WHERE device_id=%s", (ident,))
    if action == "reinitialize":
        cursor.execute("DELETE FROM ssh_withdrawals WHERE device_id=%s", (ident,))
    else:
        cursor.execute("UPDATE ssh_withdrawals SET phase='withdrawn' WHERE device_id=%s", (ident,))


def queue_key_removals(cursor):
    """Move obsolete keys out of service before attempting any external cleanup."""
    from monitoring.services.ssh_personal import collection_login, login_for

    cursor.execute("""SELECT h.device_id,h.dtype,h.enabled FROM ssh_key_managers m
                      JOIN ssh_hosts h ON h.device_id=m.device_id
                      JOIN devices d ON h.device_id=CAST(d.id AS BINARY)
                      WHERE NOT EXISTS (SELECT 1 FROM ssh_withdrawals w WHERE w.device_id=h.device_id)
                      ORDER BY h.device_id FOR UPDATE""")
    devices = cursor.fetchall()
    if not devices:
        return
    grants = active_ssh_grants(cursor)
    for device_id, dtype, enabled in devices:
        levels = personal_subjects(cursor, dtype=dtype, device_id=device_id, with_levels=True,
                                   grants=grants) if enabled else {}
        keep = {login_for(user, device_id, False) for user in levels}
        keep.update(collection_login(user, device_id) for user, level in levels.items() if level == "admin")
        keep.update(login_for(user, device_id, True) for user, level in levels.items() if level == "admin")
        cursor.execute("""SELECT login,key_id,public_key FROM ssh_personal_keys
                          WHERE device_id=%s AND login<>'itops-enroll' FOR UPDATE""", (device_id,))
        for login, key_id, public in cursor.fetchall():
            if login in keep or not re.fullmatch(r"i[tac]-[a-z0-9-]{1,10}-[a-f0-9]{16}", login):
                continue
            cursor.execute("""INSERT INTO ssh_key_removals(key_id,device_id,login,public_key)
                              VALUES (%s,%s,%s,%s)""", (key_id, device_id, login, public))
            cursor.execute("DELETE FROM ssh_personal_keys WHERE device_id=%s AND key_id=%s", (device_id, key_id))


def pending_key_removals(cursor):
    cursor.execute("""SELECT r.key_id,r.device_id,r.login,r.public_key,r.vault_done,
                             h.address,h.port,h.approved_key,k.key_id,k.public_key,k.fingerprint,m.root_keys,m.host_key
                      FROM ssh_key_removals r JOIN ssh_hosts h ON h.device_id=r.device_id
                      JOIN ssh_key_managers m ON m.device_id=h.device_id
                      JOIN ssh_personal_keys k ON k.device_id=h.device_id AND k.login='itops-enroll'
                           AND m.key_id=k.key_id WHERE NOT EXISTS (SELECT 1 FROM ssh_withdrawals w WHERE w.device_id=r.device_id)
                      ORDER BY r.device_id,r.key_id""")
    jobs = []
    for key, device, login, public, done, address, port, host, ref, enroll, fp, root, pinned in cursor.fetchall():
        binding = ConnectionBinding("itops-enroll", "personal", address, port, pinned, "deny",
                                    "personal", ref, enroll, fp, root_keys=bool(root)) if pinned == host else None
        jobs.append((key, device, login, public, bool(done), binding))
    return jobs


def personal_key(cursor, device_id, login, create):
    from monitoring.services.ssh_terminal import KeyRecord

    cursor.execute("""SELECT key_id,public_key,fingerprint FROM ssh_personal_keys
                      WHERE device_id=%s AND login=%s FOR UPDATE""", (device_id, login))
    row = cursor.fetchone()
    if row:
        return KeyRecord(*row)
    cursor.execute("SELECT key_id FROM ssh_key_removals WHERE device_id=%s AND login=%s", (device_id, login))
    if cursor.fetchone():
        raise ValueError("Le retrait de la clé précédente est encore en attente.")
    record = create()
    cursor.execute("""INSERT INTO ssh_personal_keys(device_id,login,key_id,public_key,fingerprint)
                      VALUES (%s,%s,%s,%s,%s)""",
                   (device_id, login, record.reference, record.public_key, record.fingerprint))
    return record


def write_personal_roles(cursor, *, dtype, device_id, current, values):
    roles = values["roles"]
    denied = set(values.get("denied_roles", ()))
    if denied.intersection(roles) or not denied.issubset(current["eligible_roles"]):
        raise ValueError("Exception SSH incorrecte.")
    prepare = values.get("prepare", False)
    if roles or prepare:
        if not current["host_enabled"] or not current["approved_key"]:
            raise ValueError("Activez le terminal et vérifiez la clé de l’hôte au préalable.")
        if not set(roles).issubset(current["eligible_roles"]):
            raise ValueError("Droit de connexion SSH manquant.")
        if any(admin and role not in current["admin_eligible"] for role, admin in roles.items()):
            raise ValueError("Droit d’élévation absent pour ce rôle.")
        cursor.execute("""SELECT r.role_code,a.account_id FROM ssh_account_roles r
                          JOIN ssh_accounts a ON a.account_id=r.account_id WHERE a.device_id=%s FOR UPDATE""",
                       (device_id,))
        bindings = [(role, account) for role, account in cursor.fetchall() if role in roles]
        if bindings:
            conflicts = {role for role, _ in bindings}
            if (not values.get("transfer_primary") or not conflicts.issubset(current["roles"])
                    or any(account != current["account_id"] for _, account in bindings)):
                raise ValueError("Retirez d’abord ce rôle des comptes SSH partagés.")
            # Only the versioned primary binding may be replaced. Secondary accounts stay untouched.
            cursor.executemany("DELETE FROM ssh_account_roles WHERE account_id=%s AND role_code=%s",
                               [(current["account_id"], role) for role in sorted(conflicts)])
            if not set(current["roles"]) - conflicts:
                cursor.execute("UPDATE ssh_accounts SET enabled=0 WHERE account_id=%s", (current["account_id"],))
        personal_key(cursor, device_id, "itops-enroll", values["create"])
    if not current["approved_key"]:
        raise ValueError("Vérifiez la clé de l’hôte au préalable.")
    approve_scope(cursor, device_id, current["scope"])
    # A temporarily ineligible role is absent from the editor. Keep its exceptions.
    for role in current["eligible_roles"]:
        cursor.execute("DELETE FROM ssh_personal_roles WHERE device_id=%s AND role_code=%s", (device_id, role))
    if roles or denied:
        cursor.executemany("INSERT INTO ssh_personal_roles(device_id,role_code,allow_admin) VALUES (%s,%s,%s)",
                           [(device_id, role, int(admin)) for role, admin in roles.items()] +
                           [(device_id, role, -1) for role in denied])
