#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Ce script doit etre execute en root."
  exit 1
fi

APP_DIR="${APP_DIR:-/opt/itops}"
BRANCH="${BRANCH:-main}"
SERVICE_NAME="${SERVICE_NAME:-itops}"
STORAGE_HELPER="${STORAGE_HELPER:-/usr/local/sbin/itops-storage-helper}"
STORAGE_SUDOERS="${STORAGE_SUDOERS:-/etc/sudoers.d/itops-storage-helper}"
VISUDO_BIN="${VISUDO_BIN:-/usr/sbin/visudo}"
DATA_DIR="${DATA_DIR:-/var/lib/itops}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8080/health}"

if [ ! -d "${APP_DIR}/.git" ]; then
  echo "Repository introuvable dans ${APP_DIR}"
  exit 1
fi

if [ -n "$(git -C "${APP_DIR}" status --porcelain --untracked-files=no)" ]; then
  echo "Des fichiers suivis ont ete modifies dans ${APP_DIR}. Mise a jour annulee."
  exit 1
fi

echo "[1/6] Mise a jour du code (${BRANCH})"
git -C "${APP_DIR}" fetch origin --prune
if ! git -C "${APP_DIR}" show-ref --verify --quiet "refs/remotes/origin/${BRANCH}"; then
  echo "Branche origin/${BRANCH} introuvable. Mise a jour annulee."
  exit 1
fi
if git -C "${APP_DIR}" show-ref --verify --quiet "refs/heads/${BRANCH}"; then
  git -C "${APP_DIR}" switch "${BRANCH}"
else
  git -C "${APP_DIR}" switch --track -c "${BRANCH}" "origin/${BRANCH}"
fi
git -C "${APP_DIR}" merge --ff-only "origin/${BRANCH}"
bash "${APP_DIR}/scripts/linux/production_checkout.sh" "${APP_DIR}"

echo "[2/6] Mise a jour des prerequis et du helper stockage"
# shellcheck source=scripts/linux/runtime_dependencies.sh
. "${APP_DIR}/scripts/linux/runtime_dependencies.sh"
ensure_itops_system_dependencies "${APP_DIR}"
APP_USER="${APP_USER:-$(systemctl show "${SERVICE_NAME}" -p User --value 2>/dev/null || true)}"
APP_USER="${APP_USER:-root}"
if [ -z "${APP_USER}" ]; then
  APP_USER="root"
fi
APP_GROUP="${APP_GROUP:-$(systemctl show "${SERVICE_NAME}" -p Group --value 2>/dev/null || true)}"
APP_GROUP="${APP_GROUP:-${APP_USER}}"
if [ -z "${APP_GROUP}" ]; then
  APP_GROUP="${APP_USER}"
fi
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
mkdir -p /mnt/itops-storage /etc/itops/smb "${DATA_DIR}" "${DATA_DIR}/linked_files"
if id -u "${APP_USER}" >/dev/null 2>&1; then
  chown -R "${APP_USER}:${APP_GROUP}" "${DATA_DIR}"
  chown "${APP_USER}:${APP_GROUP}" /mnt/itops-storage
fi
chmod 0770 /mnt/itops-storage
chmod 0750 "${DATA_DIR}" "${DATA_DIR}/linked_files"
chmod 0700 /etc/itops/smb
if [ -f /etc/default/itops ]; then
  ensure_itops_production_environment /etc/default/itops
  if ! grep -q '^NMP_STORAGE_HELPER=' /etc/default/itops; then
    printf "NMP_STORAGE_HELPER='%s'\n" "${STORAGE_HELPER}" >> /etc/default/itops
  fi
  if ! grep -q '^NMP_APP_USER=' /etc/default/itops; then
    printf "NMP_APP_USER='%s'\n" "${APP_USER}" >> /etc/default/itops
  fi
fi

echo "[3/6] Mise a jour et verification des dependances Python et web"
ensure_itops_application_dependencies "${APP_DIR}" /etc/default/itops

echo "[4/6] Redemarrage du service"
systemctl daemon-reload
systemctl restart "${SERVICE_NAME}"

echo "[5/6] Verification et logs"
systemctl --no-pager --full status "${SERVICE_NAME}" || true
journalctl -u "${SERVICE_NAME}" -n 80 --no-pager || true

echo "[6/6] Healthcheck"
for _ in $(seq 1 30); do
  if curl -fsS "${HEALTH_URL}"; then
    echo ""
    exit 0
  fi
  sleep 1
done
echo "Healthcheck indisponible apres 30 secondes."
systemctl --no-pager --full status "${SERVICE_NAME}" || true
journalctl -u "${SERVICE_NAME}" -n 120 --no-pager || true
exit 1
