#!/usr/bin/env bash
# Shared runtime prerequisites. Sourced by bootstrap and upgrade; no action on import.

ensure_itops_production_environment() {
  local env_file="$1"
  if grep -q '^[[:space:]]*NMP_ENVIRONMENT[[:space:]]*=' "$env_file"; then
    sed -i "s/^[[:space:]]*NMP_ENVIRONMENT[[:space:]]*=.*/NMP_ENVIRONMENT='production'/" "$env_file"
  else
    printf "NMP_ENVIRONMENT='production'\n" >> "$env_file"
  fi
}

ensure_itops_system_dependencies() {
  local app_root="$1" package
  local -a packages=()
  while IFS= read -r package || [ -n "$package" ]; do
    case "$package" in ''|'#'*) continue ;; esac
    if [[ ! "$package" =~ ^[a-z0-9][a-z0-9+.-]*$ ]]; then
      echo "Paquet invalide dans deployment/debian-packages.txt" >&2
      return 1
    fi
    packages+=("$package")
  done < "${app_root}/deployment/debian-packages.txt"
  if [ "${#packages[@]}" -eq 0 ]; then
    echo "Liste des prerequis systeme vide." >&2
    return 1
  fi
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y || return
  apt-get install -y "${packages[@]}"
}

ensure_itops_application_dependencies() {
  local app_root="$1"
  if [ ! -x "${app_root}/.venv/bin/python" ]; then
    python3 -m venv "${app_root}/.venv" || return
  fi
  "${app_root}/.venv/bin/python" -m pip install --upgrade pip || return
  "${app_root}/.venv/bin/python" -m pip install -r "${app_root}/requirements.txt" || return
  "${app_root}/.venv/bin/python" -m pip check || return
  "${app_root}/.venv/bin/python" "${app_root}/scripts/install_runtime_assets.py" --root "${app_root}" || return
  ensure_itops_map_dependencies "${app_root}" "${2-/etc/default/itops}"
}

ensure_itops_map_dependencies() {
  local app_root="$1" env_file="${2-/etc/default/itops}"
  local -a map_options=(--ensure)
  if [ -n "$env_file" ] && [ -f "$env_file" ]; then
    map_options+=(--env-file "$env_file")
  fi
  echo "Verification des fonds IGN locaux (plan, photographie et contour communal)"
  (
    cd "${app_root}" || exit 1
    umask 022
    .venv/bin/python -m scripts.prepare_local_maps "${map_options[@]}"
  )
}
