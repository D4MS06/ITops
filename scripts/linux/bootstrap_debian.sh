#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Ce script doit etre execute en root."
  exit 1
fi

REPO_URL="${REPO_URL:-https://github.com/D4MS06/ITops.git}"
BRANCH="${BRANCH:-main}"
APP_DIR="${APP_DIR:-/opt/itops}"
APP_USER="${APP_USER:-root}"
APP_GROUP="${APP_GROUP:-root}"
APP_HOST="${APP_HOST:-0.0.0.0}"
APP_PORT="${APP_PORT:-8080}"
DB_HOST="${DB_HOST:-127.0.0.1}"
DB_PORT="${DB_PORT:-3306}"
DB_USER="${DB_USER:-itops}"
DB_PASSWORD="${DB_PASSWORD:-ChangeMoiFort!}"
DB_NAME="${DB_NAME:-itops}"
MARIADB_ROOT_BOOTSTRAP_PASSWORD="${MARIADB_ROOT_BOOTSTRAP_PASSWORD:-MDPFort1234!}"
REVERSE_PROXY_TYPE="${REVERSE_PROXY_TYPE:-aucun}"
PUBLIC_URL="${PUBLIC_URL:-}"

CONFIG_DIR="/etc/itops"
LOG_DIR="/var/log/itops"
DATA_DIR="/var/lib/itops"
ENV_FILE="/etc/default/itops"
SETUP_STATE_FILE="${CONFIG_DIR}/setup_installation.json"
SETUP_TOKEN_FILE="${CONFIG_DIR}/setup.token"
HEBERGEMENT_CONFIG_FILE="${CONFIG_DIR}/hebergement_web.json"
SERVICE_FILE="/etc/systemd/system/itops.service"
PRESTART_SCRIPT="/usr/local/lib/itops/itops-prestart.sh"
STORAGE_HELPER="/usr/local/sbin/itops-storage-helper"
STORAGE_SUDOERS="/etc/sudoers.d/itops-storage-helper"
VISUDO_BIN="${VISUDO_BIN:-/usr/sbin/visudo}"
INSTALLED_MARKER="/etc/itops/.installed"

if [ -f "${INSTALLED_MARKER}" ] || [ -f "${SERVICE_FILE}" ] || [ -f "${ENV_FILE}" ] || [ -d "${APP_DIR}/.git" ]; then
  echo "Installation existante detectee."
  echo "Le bootstrap est reserve a une primo-installation."
  echo "Aucune modification n'a ete appliquee."
  exit 2
fi

EXISTING_ROOT_PASSWORD=""
if [ -f "${ENV_FILE}" ]; then
  # shellcheck disable=SC1090
  . "${ENV_FILE}" || true
  EXISTING_ROOT_PASSWORD="${NMP_MARIADB_ROOT_PASSWORD:-}"
fi

echo "[1/8] Installation des prerequis systeme"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
# Minimum needed to fetch the shared runtime prerequisites from the repository.
apt-get install -y --no-upgrade git ca-certificates

echo "[2/8] Preparation des dossiers"
mkdir -p "${CONFIG_DIR}" "${LOG_DIR}" "${DATA_DIR}" "${DATA_DIR}/linked_files" /opt
if id -u "${APP_USER}" >/dev/null 2>&1; then
  chown -R "${APP_USER}:${APP_GROUP}" "${DATA_DIR}" "${LOG_DIR}"
fi
chmod 750 "${CONFIG_DIR}" "${LOG_DIR}" "${DATA_DIR}"
chmod 750 "${DATA_DIR}/linked_files"

echo "[3/8] Recuperation du code"
if [ -d "${APP_DIR}/.git" ]; then
  git -C "${APP_DIR}" fetch --all --prune
  git -C "${APP_DIR}" checkout "${BRANCH}"
  git -C "${APP_DIR}" pull --ff-only origin "${BRANCH}"
else
  git clone --sparse --branch "${BRANCH}" "${REPO_URL}" "${APP_DIR}"
fi

# The shared setup script is read from Git because this clone initially contains only root files.
PRODUCTION_CHECKOUT="$(git -C "${APP_DIR}" show HEAD:scripts/linux/production_checkout.sh)"
bash -s -- "${APP_DIR}" <<< "${PRODUCTION_CHECKOUT}"

# shellcheck source=scripts/linux/runtime_dependencies.sh
. "${APP_DIR}/scripts/linux/runtime_dependencies.sh"
ensure_itops_system_dependencies "${APP_DIR}"
systemctl enable --now mariadb
systemctl disable --now nginx caddy >/dev/null 2>&1 || true

echo "[3b/8] Installation helper stockage systeme"
install -o root -g root -m 0750 "${APP_DIR}/scripts/linux/itops_storage_helper.py" "${STORAGE_HELPER}"
if [ "${APP_USER}" != "root" ]; then
  cat > "${STORAGE_SUDOERS}" <<EOF
${APP_USER} ALL=(root) NOPASSWD: ${STORAGE_HELPER} *
EOF
  chmod 0440 "${STORAGE_SUDOERS}"
  "${VISUDO_BIN}" -cf "${STORAGE_SUDOERS}" >/dev/null
else
  rm -f "${STORAGE_SUDOERS}"
fi
mkdir -p /mnt/itops-storage /etc/itops/smb
if id -u "${APP_USER}" >/dev/null 2>&1; then
  chown "${APP_USER}:${APP_GROUP}" /mnt/itops-storage
fi
chmod 0770 /mnt/itops-storage
chmod 0700 /etc/itops/smb

echo "[4/8] Installation et verification des dependances Python et web"
NMP_CARTOGRAPHY_DIR="${NMP_CARTOGRAPHY_DIR:-${APP_DIR}/.map-data}"
export NMP_CARTOGRAPHY_DIR
ensure_itops_application_dependencies "${APP_DIR}" ""

echo "[5/8] Configuration MariaDB"
MYSQL_ROOT_ARGS=(-u root)
if mysql "${MYSQL_ROOT_ARGS[@]}" -e "SELECT 1" >/dev/null 2>&1; then
  true
elif [ -n "${EXISTING_ROOT_PASSWORD}" ] && mysql -u root -p"${EXISTING_ROOT_PASSWORD}" -e "SELECT 1" >/dev/null 2>&1; then
  MYSQL_ROOT_ARGS=(-u root -p"${EXISTING_ROOT_PASSWORD}")
elif [ -n "${MARIADB_ROOT_BOOTSTRAP_PASSWORD}" ] && mysql -u root -p"${MARIADB_ROOT_BOOTSTRAP_PASSWORD}" -e "SELECT 1" >/dev/null 2>&1; then
  MYSQL_ROOT_ARGS=(-u root -p"${MARIADB_ROOT_BOOTSTRAP_PASSWORD}")
else
  echo "Impossible d'authentifier root MariaDB automatiquement."
  echo "Definissez MARIADB_ROOT_BOOTSTRAP_PASSWORD avec le mot de passe root actuel puis relancez le bootstrap."
  exit 1
fi

mysql "${MYSQL_ROOT_ARGS[@]}" <<SQL
CREATE DATABASE IF NOT EXISTS \`${DB_NAME}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '${DB_USER}'@'${DB_HOST}' IDENTIFIED BY '${DB_PASSWORD}';
ALTER USER '${DB_USER}'@'${DB_HOST}' IDENTIFIED BY '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON \`${DB_NAME}\`.* TO '${DB_USER}'@'${DB_HOST}';
CREATE USER IF NOT EXISTS '${DB_USER}'@'localhost' IDENTIFIED BY '${DB_PASSWORD}';
ALTER USER '${DB_USER}'@'localhost' IDENTIFIED BY '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON \`${DB_NAME}\`.* TO '${DB_USER}'@'localhost';
CREATE USER IF NOT EXISTS '${DB_USER}'@'127.0.0.1' IDENTIFIED BY '${DB_PASSWORD}';
ALTER USER '${DB_USER}'@'127.0.0.1' IDENTIFIED BY '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON \`${DB_NAME}\`.* TO '${DB_USER}'@'127.0.0.1';
ALTER USER IF EXISTS 'root'@'localhost' IDENTIFIED BY '${MARIADB_ROOT_BOOTSTRAP_PASSWORD}';
ALTER USER IF EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '${MARIADB_ROOT_BOOTSTRAP_PASSWORD}';
FLUSH PRIVILEGES;
SQL

echo "[6/8] Ecriture des fichiers de configuration"
SETUP_TOKEN="$("${APP_DIR}/.venv/bin/python" - <<'PY'
import secrets
print(secrets.token_urlsafe(24))
PY
)"
printf "%s\n" "${SETUP_TOKEN}" > "${SETUP_TOKEN_FILE}"
chmod 600 "${SETUP_TOKEN_FILE}"
cat > "${SETUP_STATE_FILE}" <<JSON
{
  "completed": false,
  "completed_at": "",
  "completed_by": "",
  "reverse_proxy_type": "",
  "public_url": ""
}
JSON
chmod 640 "${SETUP_STATE_FILE}"

cat > "${HEBERGEMENT_CONFIG_FILE}" <<JSON
{
  "hote_ecoute": "${APP_HOST}",
  "port_ecoute": ${APP_PORT},
  "demarrage_auto_service": true,
  "utiliser_url_publique_reverse_proxy": $( [ -n "${PUBLIC_URL}" ] && echo "true" || echo "false" ),
  "url_publique": "${PUBLIC_URL}",
  "reverse_proxy_actif": $( [ "${REVERSE_PROXY_TYPE}" = "aucun" ] && echo "false" || echo "true" ),
  "reverse_proxy_type": "${REVERSE_PROXY_TYPE}"
}
JSON
chmod 640 "${HEBERGEMENT_CONFIG_FILE}"

cat > "${ENV_FILE}" <<EOF
NMP_ENVIRONMENT='production'
NMP_MARIADB_HOST='${DB_HOST}'
NMP_MARIADB_PORT='${DB_PORT}'
NMP_MARIADB_USER='${DB_USER}'
NMP_MARIADB_PASSWORD='${DB_PASSWORD}'
NMP_MARIADB_DATABASE='${DB_NAME}'
NMP_MARIADB_ROOT_PASSWORD='${MARIADB_ROOT_BOOTSTRAP_PASSWORD}'
NMP_MARIADB_BIN_DIR='/usr/bin'
NMP_HEBERGEMENT_CONFIG='${HEBERGEMENT_CONFIG_FILE}'
NMP_SETUP_CONFIG='${SETUP_STATE_FILE}'
NMP_SETUP_TOKEN_FILE='${SETUP_TOKEN_FILE}'
NMP_INSTALL_ENV_PATH='${ENV_FILE}'
NMP_AUTH_STORE_PATH='/etc/itops/auth.json'
NMP_DATA_DIR='${DATA_DIR}'
NMP_CARTOGRAPHY_DIR='${NMP_CARTOGRAPHY_DIR}'
NMP_APP_USER='${APP_USER}'
NMP_STORAGE_HELPER='${STORAGE_HELPER}'
EOF
chmod 600 "${ENV_FILE}"

mkdir -p "$(dirname "${PRESTART_SCRIPT}")"
cat > "${PRESTART_SCRIPT}" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

SETUP_STATE_FILE="${NMP_SETUP_CONFIG:-/etc/itops/setup_installation.json}"
if [ ! -f "${SETUP_STATE_FILE}" ]; then
  exit 0
fi
if ! grep -q '"completed"[[:space:]]*:[[:space:]]*true' "${SETUP_STATE_FILE}"; then
  exit 0
fi

for _ in $(seq 1 30); do
  mysqladmin ping \
    -h"${NMP_MARIADB_HOST:-127.0.0.1}" \
    -P"${NMP_MARIADB_PORT:-3306}" \
    --silent >/dev/null 2>&1 && break
  sleep 1
done

mysql \
  -h"${NMP_MARIADB_HOST:-127.0.0.1}" \
  -P"${NMP_MARIADB_PORT:-3306}" \
  -u"${NMP_MARIADB_USER:-itops}" \
  --password="${NMP_MARIADB_PASSWORD:-}" \
  -D"${NMP_MARIADB_DATABASE:-itops}" \
  -e "SELECT 1" >/dev/null
EOF
chmod 750 "${PRESTART_SCRIPT}"

echo "[7/8] Installation service systemd"
cat > "${SERVICE_FILE}" <<EOF
[Unit]
Description=ITops Web Service
After=network-online.target mariadb.service
Wants=network-online.target

[Service]
Type=simple
User=${APP_USER}
Group=${APP_GROUP}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${ENV_FILE}
ExecStartPre=${PRESTART_SCRIPT}
ExecStart=${APP_DIR}/.venv/bin/python main.py --mode server --host ${APP_HOST} --port ${APP_PORT}
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

echo "[8/8] Activation du service"
systemctl daemon-reload
set +e
systemctl enable --now itops
SERVICE_START_RC=$?
set -e
sleep 1
if [ "${SERVICE_START_RC}" -ne 0 ] || ! systemctl is-active --quiet itops; then
  echo "Le service itops n'est pas actif apres installation."
  if [ "${SERVICE_START_RC}" -ne 0 ]; then
    echo "Retour systemctl enable --now itops: ${SERVICE_START_RC}"
  fi
  systemctl --no-pager --full status itops || true
  journalctl -u itops -n 120 --no-pager || true
  exit 1
fi
systemctl --no-pager --full status itops

cat > "${INSTALLED_MARKER}" <<EOF
installed_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
branch=${BRANCH}
repo=${REPO_URL}
EOF
chmod 600 "${INSTALLED_MARKER}"

IP_CANDIDATE="$(hostname -I | awk '{print $1}')"
echo ""
echo "Installation technique terminee."
echo "Wizard web: http://${IP_CANDIDATE}:${APP_PORT}/setup"
echo "Token setup : ${SETUP_TOKEN}"
echo "Apres finalisation wizard, redemarre: systemctl restart itops"
