"""Preflight checks for Linux enrollment. Package installation is an explicit step."""
import re
import shlex

TOOLS = ("/usr/bin/python3", "/usr/sbin/useradd", "/bin/bash", "/usr/bin/sudo", "/usr/sbin/visudo")
SUDO_TOOLS = frozenset(TOOLS[-2:])
APT = ("LC_ALL=C DEBIAN_FRONTEND=noninteractive /usr/bin/apt-get "
       "-o Acquire::Retries=0 -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15 "
       "-o APT::Get::AllowUnauthenticated=false -o Acquire::AllowInsecureRepositories=false ")
INSTALL = "--no-remove --no-upgrade --no-install-recommends install sudo"


_SUDO_POLICY_CHECK = """from pathlib import Path
import grp
import pwd

group = grp.getgrnam('sudo')
members = bool(group.gr_mem) or any(u.pw_gid == group.gr_gid and u.pw_uid != 0 for u in pwd.getpwall())
rules = Path('/etc/sudoers.d')

def effective(path):
    if '.' in path.name or path.name.endswith('~'):
        return False
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        return True
    for line in path.read_bytes().splitlines():
        line = line.strip()
        if line and (not line.startswith(b'#') or line.startswith(b'#include') or line[1:2].isdigit()):
            return True
    return False

active = rules.is_dir() and any(effective(f) for f in rules.iterdir())
print(int(members), int(active))"""


async def check_existing_policy(conn):
    check = await conn.run(shlex.join(["/usr/bin/python3", "-I", "-c", _SUDO_POLICY_CHECK]), timeout=10)
    if check.exit_status != 0 or check.stdout.strip() != "0 0":
        raise ValueError("Le groupe sudo ou des règles existantes nécessitent une vérification par un administrateur.")


class SudoRequired(Exception):
    """The host is eligible for a separately confirmed sudo installation."""


async def missing_tools(conn, tools=TOOLS):
    missing = []
    for path in tools:
        result = await conn.run("test -x " + path, timeout=8)
        if result.exit_status == 1:
            missing.append(path)
        elif result.exit_status != 0:
            raise ValueError("Impossible de vérifier les prérequis de la cible Linux.")
    return missing


def sudo_only(plan):
    operations = [line.split() for line in plan.splitlines()
                  if line.startswith(("Inst ", "Conf ", "Remv ", "Purg "))]
    if [parts[:2] for parts in operations] != [["Inst", "sudo"], ["Conf", "sudo"]]:
        raise ValueError("APT prévoit d’autres changements. Installation de sudo suspendue.")
    match = re.search(r"^Inst sudo \(([a-zA-Z0-9.+:~-]+) ", plan, re.MULTILINE)
    if not match:
        raise ValueError("Version du paquet sudo non vérifiable.")
    return match.group(1)


async def install_sudo(conn):
    # Proxmox separates Debian base packages from subscription repositories.
    # Limit this invocation to the existing Debian source when available.
    apt = APT
    debian = await conn.run("test -s /etc/apt/sources.list.d/debian.sources", timeout=8)
    if debian.exit_status == 0:
        apt += "-o Dir::Etc::sourcelist=/etc/apt/sources.list.d/debian.sources -o Dir::Etc::sourceparts=- "
    elif debian.exit_status != 1:
        raise ValueError("Impossible de vérifier les sources APT.")
    audit = await conn.run("LC_ALL=C /usr/bin/dpkg --audit", timeout=15)
    if audit.exit_status != 0 or audit.stdout.strip():
        raise ValueError("Des paquets sont en attente de configuration. Vérifiez dpkg sur la cible.")
    refresh = await conn.run(apt + "-o APT::Update::Error-Mode=any --no-list-cleanup update", timeout=120)
    if refresh.exit_status != 0:
        raise ValueError("Actualisation APT impossible. Vérifiez les dépôts, leur signature, le réseau et les verrous APT.")
    plan = await conn.run(apt + "--simulate " + INSTALL, timeout=30)
    if plan.exit_status != 0:
        raise ValueError("Le paquet sudo est indisponible ou incompatible dans les dépôts configurés.")
    version = sudo_only(plan.stdout)
    await check_existing_policy(conn)
    result = await conn.run(apt + "--assume-yes " + INSTALL + "=" + version, timeout=150)
    if result.exit_status != 0:
        raise ValueError("L’installation de sudo a échoué. Vérifiez l’état d’APT avant de réessayer.")


async def check_prerequisites(conn, *, allow_package, confirmed, detect_native=False):
    missing = await missing_tools(conn)
    if detect_native and set(missing) == SUDO_TOOLS:
        for path in ("/usr/bin/su", "/bin/su"):
            if not await missing_tools(conn, (path,)):
                if confirmed:
                    raise ValueError("su est disponible. Relancez la préparation sans installation de paquet.")
                return path
    if not missing:
        return
    if allow_package and set(missing) == SUDO_TOOLS:
        check = await conn.run("test -r /etc/debian_version && test -x /usr/bin/apt-get && "
                               "test -x /usr/bin/dpkg && test -x /usr/bin/dpkg-query && "
                               "test ! -e /etc/sudoers && test ! -e /usr/bin/sudo && "
                               "test ! -e /usr/sbin/visudo && test \"$(id -u)\" = 0", timeout=8)
        if check.exit_status == 0:
            package = await conn.run("LC_ALL=C /usr/bin/dpkg-query -W sudo", timeout=8)
            if package.exit_status == 1:
                await check_existing_policy(conn)
                if not confirmed:
                    raise SudoRequired
                await install_sudo(conn)
                missing = await missing_tools(conn)
                if not missing:
                    return
    raise ValueError("Outils Linux absents ou non exécutables sur la cible : " + ", ".join(missing) + ".")
