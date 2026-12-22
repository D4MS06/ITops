"""Role-based SSH access. The inventory is evaluated again on every authorization."""
import json

LEVELS = ("deny", "user", "admin")
FIELDS = ("dtype", "os", "site", "vlan", "group")


def is_linux_server(dtype, subtype):
    return dtype == "server" and (subtype or "").strip().casefold() in {
        "linux", "proxmoxve", "proxmox ve",
    }


def personal_level(grants, status, overrides, *, for_secret=False):
    levels = {**status["inherited"], **dict.fromkeys(status["pending_roles"], "deny"), **overrides}
    applicable = {role: levels[role] for role in grants if role in levels and "ssh_connect" in grants[role]}
    if not applicable:
        return None
    if "deny" in applicable.values():
        return "deny"
    # Only an explicit role-wide session grant can lift a standard assignment.
    # A denial, a pending review or another standard role still limits the session.
    if not for_secret:
        for role in applicable:
            if {"ssh_elevate", "ssh_role_admin"}.issubset(grants[role]):
                applicable[role] = "admin"
    required = {"ssh_elevate"}
    if for_secret:
        required.update(("ssh_manage_privileges", "credentials_manage"))
    if "user" in applicable.values() or not any(required.issubset(grants[role]) for role in applicable):
        return "user"
    return "admin"


def restricted_devices(manager, subject):
    """Inventory rights alone never give access to a bootstrap password."""
    enrolled = manager.ssh_enrollment_devices()
    if not enrolled:
        return set()
    grants = manager.subject_module_grants(subject=subject, module_code="network_equipment")
    required = {"ssh_connect", "ssh_manage_privileges", "ssh_elevate", "credentials_manage"}
    restricted = {str(device).strip().casefold() for device in enrolled}
    if any(required.issubset(rights) for rights in grants.values()):
        for device in manager.ssh_enrollment_status():
            if (device["enabled"] and device["enrollment"] and
                    personal_level(grants, device, device["overrides"], for_secret=True) == "admin"):
                restricted.discard(device["id"].strip().casefold())
    return restricted


def protected_access(restricted, device_id, access):
    return access.strip().casefold() == "ssh" and str(device_id).strip().casefold() in restricted


def scope(dtype, subtype, raw):
    data = json.loads(raw or "{}")
    if not isinstance(data, dict):
        raise ValueError("Champs d’équipement invalides.")

    def value(key):
        item = data.get(key)
        return str(item).strip() if type(item) in (str, int) else ""

    return dict(dtype=dtype, os=subtype.strip(), site=value("site"), vlan=value("vlan"),
                group=value("groupe") or value("group"))


def validate_rule(rule, eligible, elevated):
    if not rule["name"].strip() or not any(rule[key].strip() for key in FIELDS):
        raise ValueError("Indiquez un nom et au moins un critère.")
    if rule["role"] not in eligible:
        raise ValueError("Ce rôle ne dispose pas du droit de connexion SSH.")
    if rule["level"] == "admin" and rule["role"] not in elevated:
        raise ValueError("Le rôle doit disposer du droit d’élévation.")


def inherited(rules, target):
    result = {}
    for rule in rules:
        if all(not rule[key] or rule[key] == target[key] for key in FIELDS):
            role = rule["role"]
            if role not in result or LEVELS.index(rule["level"]) < LEVELS.index(result[role]):
                result[role] = rule["level"]
    return result


def exceptions(rows):
    return {role: {-1: "deny", 0: "user", 1: "admin"}[level] for role, level in rows}
