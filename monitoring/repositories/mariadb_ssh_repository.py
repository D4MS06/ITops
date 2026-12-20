"""SSH inventory bindings. Secrets remain in SettingsSecretsStore."""
import re
from dataclasses import dataclass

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
    # Restored databases may predate a change to the server's default collation.
    cursor.execute("""SELECT COLLATION_NAME FROM information_schema.COLUMNS
                      WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='auth_roles' AND COLUMN_NAME='code'""")
    role_collation = cursor.fetchone()[0]
    if not re.fullmatch(r"utf8mb4_[a-zA-Z0-9_]+", role_collation):
        raise ValueError("Collation incompatible pour auth_roles.code")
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


def resolve_binding(cursor, *, subject, dtype, device_id):
    """Require the same active role to grant both SSH and the selected account."""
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
    bindings = {ConnectionBinding(*row[:-1]) for row in cursor.fetchall()
                if "ssh_connect" in decode_module_permissions(row[-1])}
    if len(bindings) != 1:
        raise PermissionError("Accès SSH absent ou ambigu")
    binding = bindings.pop()
    if not (binding.host_key.strip() and binding.address.strip() and 1 <= binding.port <= 65535
            and binding.policy in {"allow", "confirm", "deny"}
            and (binding.method == "password" or
                 (binding.method == "key" and binding.key_id and binding.public_key and binding.fingerprint))):
        raise PermissionError("Configuration SSH à vérifier")
    return binding


def read_terminal_config(cursor, *, dtype, device_id, lock=False):
    """Lock the inventory row even on first creation to serialize concurrent edits."""
    suffix = " FOR UPDATE" if lock else ""
    cursor.execute("SELECT ip FROM devices WHERE id=%s AND dtype=%s" + suffix, (device_id, dtype))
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
                  enabled=False, account_id=None, method="password", active_key=None, roles=[])
    if row:
        config.update(port=row[2], approved_key=row[3], policy=row[4], enabled=bool(row[5] and row[8]),
                      account_id=row[6], method=row[7] or "password", active_key=row[9])
        cursor.execute("SELECT role_code FROM ssh_account_roles WHERE account_id=%s ORDER BY role_code" + suffix,
                       (row[6],))
        config["roles"] = [value[0] for value in cursor.fetchall()]
    cursor.execute("""
        SELECT role_code, permissions_json FROM auth_role_modules
        WHERE module_code='network_equipment' ORDER BY role_code
    """ + suffix)
    config["eligible_roles"] = [role for role, raw in cursor.fetchall()
                                if "ssh_connect" in decode_module_permissions(raw)]
    cursor.execute("""SELECT dtype,address,port,trust_mode,trusted_sha256
                      FROM ssh_host_trust WHERE device_id=%s""" + suffix, (device_id,))
    trust = cursor.fetchone()
    if trust and trust[:3] != (dtype, config["address"], config["port"]):
        raise ValueError("La cible SSH a change. Verifiez son identite.")
    config.update(trust_configured=bool(trust), trust_mode=trust[3] if trust else "trusted",
                  reference=trust[4] if trust else "")
    return config


def write_host_trust(cursor, *, dtype, device_id, current, values):
    cursor.execute("""
        INSERT INTO ssh_host_trust(device_id,dtype,address,port,trust_mode,trusted_sha256)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE trust_mode=VALUES(trust_mode),trusted_sha256=VALUES(trusted_sha256)
    """, (device_id, dtype, current["address"], current["port"], values["mode"], values["reference"]))


def write_terminal_config(cursor, *, dtype, device_id, current, values):
    from uuid import uuid4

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
    if current["trust_configured"] and current["port"] != values["port"]:
        # Only an unpinned reference mode can reach this branch.
        cursor.execute("UPDATE ssh_host_trust SET port=%s WHERE device_id=%s", (values["port"], device_id))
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
               k.key_id,k.public_key,k.fingerprint,k.state,k.renewal_days,k.verified_at
        FROM ssh_hosts h JOIN devices d ON d.id=CAST(h.device_id AS BINARY) AND d.dtype=CAST(h.dtype AS BINARY) AND d.ip=CAST(h.address AS BINARY)
        JOIN ssh_accounts a ON a.device_id=h.device_id
        LEFT JOIN ssh_account_keys k ON k.account_id=a.account_id
    """ + where + " ORDER BY h.device_id,a.account_id,k.key_id" + suffix, args)
    accounts = {}
    for row in cursor.fetchall():
        account = accounts.setdefault(row[7], dict(
            dtype=row[0], device_id=row[1], name=row[2], address=row[3], port=row[4], host_key=row[5],
            host_enabled=bool(row[6]), account_id=row[7], slot=row[8], method=row[9],
            enabled=bool(row[10]), active_key=row[11], keys=[], roles=[]))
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
