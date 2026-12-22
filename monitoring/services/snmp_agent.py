"""Generate a bootstrap script from public SNMPv3 parameters only."""

import ipaddress
import re


AGENT_VIEWS = (
    "1.3.6.1.2.1.1",
    "1.3.6.1.2.1.2",
    "1.3.6.1.2.1.25.1",
    "1.3.6.1.2.1.25.2",
    "1.3.6.1.2.1.25.3.3",
    "1.3.6.1.4.1.2021.4",
    "1.3.6.1.4.1.2021.11",
)


def agent_system(os_name):
    name = os_name.strip().casefold().replace(" ", "")
    if name in {"proxmox", "proxmoxve"}:
        return "proxmox"
    if name in {"linux", "debian", "ubuntu", "ubuntuserver"}:
        return "linux"
    return None


def supports_agent(profile):
    return (
        profile.protocol == "snmp"
        and not profile.detect_switch
        and all(
            any(m.oid.startswith(root + ".") for root in AGENT_VIEWS)
            for m in profile.metrics
            if m.enabled
        )
    )


def generate_script(system, source_ip, username, protocol):
    if system not in ("linux", "proxmox") or protocol not in (None, "sha1", "sha256"):
        raise ValueError
    try:
        addr = ipaddress.IPv4Address(source_ip.strip())
        if (
            addr.is_loopback
            or addr.is_multicast
            or addr.is_reserved
            or addr.packed[0] == 0
        ):
            raise ValueError
    except (AttributeError, ValueError):
        return {"error": "Indiquez une IPv4 source valide du serveur ITops."}
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,31}", username):
        return {
            "error": "Nom SNMP incompatible avec le script (lettres ASCII, chiffres, _, . et -)."
        }
    return {
        "script": (
            _SCRIPT.replace(
                "@VIEWS@",
                "\n".join("view itops included ." + oid for oid in AGENT_VIEWS),
            )
            .replace("@SOURCE@", str(addr))
            .replace("@SYSTEM@", system)
            .replace("@AUTH@", "SHA" if protocol == "sha1" else "SHA-256")
            .replace("@USER@", username)
        )
    }


_SCRIPT = r"""#!/bin/bash
set +ax
unset auth REPLY
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
die() { echo "$1" >&2; exit 1; }
[[ $EUID = 0 && -t 0 ]] || die "Lancer avec sudo bash depuis un terminal."
source /etc/os-release
[[ $ID = debian || $ID = ubuntu ]] || die "Distribution non prise en charge."
if [[ @SYSTEM@ = proxmox ]]; then
    command -v pveversion >/dev/null || die "Proxmox VE absent."
fi
[[ -d /run/systemd/system ]] || die "systemd requis."
exec 9>/run/itops-snmp.lock
flock -n 9 || die "Installation en cours."
conf=/etc/snmp/snmpd.conf
db=/var/lib/snmp/snmpd.conf
drop=/etc/systemd/system/snmpd.service.d
rules=/etc/snmp/itops.nft
for f in "$conf" "$db" "$drop" "$rules" /etc/snmp/snmpd.local.conf /etc/systemd/system/snmpd.service; do
    [[ ! -e $f && ! -L $f ]] || die "Configuration existante conservée : $f"
done
command -v ss >/dev/null || die "iproute2 requis."
listeners=$(ss -H -lun 'sport = :161')
[[ -z $listeners ]] || die "UDP 161 déjà utilisé."
echo "Installation SNMPv3 @USER@ (@AUTH@ / AES-128), source autorisée @SOURCE@."
secret() {
    IFS= read -rs -p "$1 : " REPLY
    echo
    [[ $REPLY =~ ^[[:graph:]]{8,255}$ && $REPLY != *[\"\'#]* && $REPLY != *'\'* ]] ||
        die "Utiliser 8 à 255 caractères ASCII visibles sans guillemets, apostrophe, antislash ni #."
}
secret "Mot de passe d’authentification"
auth=$REPLY
secret "Mot de passe de chiffrement"
apt-get update
apt-get install -y --no-remove snmpd snmp nftables
[[ -f $conf && ! -L $conf ]] || die "Configuration du paquet absente."
expected=$(dpkg-query -W -f='${Conffiles}' snmpd | awk '$1=="/etc/snmp/snmpd.conf"{print $2}')
[[ $(md5sum "$conf" | cut -d' ' -f1) = "$expected" ]] || die "Configuration modifiée, abandon."
nft list tables >/dev/null
if nft list table inet itops_snmp >/dev/null 2>&1; then die "Table nftables déjà présente."; fi
umask 077
work=$(mktemp -d /run/itops-snmp.XXXXXXXX)
changed=no
cleanup() {
    # Remove temporary secrets even if the restoration itself fails.
    rm -f "$work/snmp.conf" "$work/create.conf"
    if [[ $changed = yes ]]; then
        systemctl stop snmpd
        cp -p "$work/original" "$conf"
        rm -f "$drop/itops.conf" "$rules"
        rmdir "$drop" 2>/dev/null || true
        nft delete table inet itops_snmp 2>/dev/null || true
        if [[ -f $work/db ]]; then cp -p "$work/db" "$db"; else rm -f "$db"; fi
        systemctl daemon-reload
        echo "Échec. Configuration du paquet restaurée, agent arrêté." >&2
    fi
    rm -f "$work"/{original,db}
    rmdir "$work" || true
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP
printf 'createUser @USER@ @AUTH@ "%s" AES "%s"\n' "$auth" "$REPLY" > "$work/create.conf"
printf 'defAuthPassphrase %s\ndefPrivPassphrase %s\n' "$auth" "$REPLY" > "$work/snmp.conf"
unset auth REPLY
cp -p "$conf" "$work/original"
systemctl stop snmpd
if [[ -f $db ]]; then cp -p "$db" "$work/db"; fi
changed=yes
mkdir -p "$drop"
cat > "$rules" <<'NFT'
add table inet itops_snmp
add chain inet itops_snmp input { type filter hook input priority -10; policy accept; }
flush chain inet itops_snmp input
add rule inet itops_snmp input iifname != "lo" udp dport 161 ip saddr != @SOURCE@ drop
NFT
nft -c -f "$rules"
printf '[Service]\nExecStartPre=+/usr/sbin/nft -f %s\n' "$rules" > "$drop/itops.conf"
chmod 755 "$drop"
chmod 644 "$drop/itops.conf"
cat > "$conf" <<'CONF'
agentAddress udp:0.0.0.0:161
@VIEWS@
rouser @USER@ priv -V itops
CONF
printf '\nincludeFile %s/create.conf\n' "$work" >> "$db"
chown Debian-snmp:Debian-snmp "$db"
chgrp Debian-snmp "$work/create.conf" "$work"
chmod 710 "$work"
chmod 640 "$work/create.conf"
systemctl daemon-reload
check() {
    SNMPCONFPATH="$work" snmpget -v3 -l authPriv -u @USER@ -a @AUTH@ -x AES -Oqv 127.0.0.1 .1.3.6.1.2.1.1.5.0
    nft list chain inet itops_snmp input >/dev/null
}
systemctl start snmpd
check
rm -f "$work/create.conf"
systemctl restart snmpd
check
systemctl enable snmpd
changed=no
echo "Test local réussi. Vérifier la connexion depuis ITops → SNMP → Affectations."
"""
