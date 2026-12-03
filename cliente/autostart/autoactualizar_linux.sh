#!/usr/bin/env bash
set -euo pipefail

# Actualización automática del kiosko AL ARRANCAR la PC (no interactiva).
#
# La corre como root el servicio biblioteca-kiosko-actualizar.service (ver
# instalar_autoactualizacion_linux.sh), que termina antes de que aparezca la
# pantalla de login. Así nunca se interrumpe a un estudiante: lo que se
# mergea a main se aplica en el siguiente encendido de cada PC.
#
# Es la versión desatendida de actualizar_linux.sh:
#   1. git fetch de origin/main en el checkout, como el DUEÑO del checkout
#      (no como root). Sin red, arranca igual con la versión instalada.
#   2. Solo sigue si el CI de GitHub Actions de ese commit terminó en verde
#      y, si está activada (git config biblioteca.verificarFirmas true), si
#      el commit tiene firma válida.
#   3. git merge --ff-only y `instalar_linux.sh --solo-codigo` (copia a /opt,
#      dependencias, reinicia el servicio).
#   4. Si la instalación falla, vuelve el checkout al commit anterior y
#      reinstala ese, para que el kiosko arranque con una versión que anda.
#
# Nunca devuelve error por falta de red o CI: el kiosko debe arrancar igual.
#
# Variables opcionales (en /etc/biblioteca-kiosko-actualizar.env):
#   UPDATE_BRANCH (default main), REQUIRE_CI (1/0), GITHUB_TOKEN
#
# Todo va envuelto en main() porque `git merge` puede reescribir este mismo
# archivo mientras bash lo ejecuta.

main() {
    local script_dir repo_dir
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    repo_dir="$(cd "$script_dir/../.." && pwd)"
    local branch="${UPDATE_BRANCH:-main}"

    if [[ $EUID -ne 0 ]]; then
        log "Debe correr como root (lo lanza biblioteca-kiosko-actualizar.service)."
        return 1
    fi

    DUENO="$(stat -c %U "$repo_dir")"
    DUENO_HOME="$(getent passwd "$DUENO" | cut -d: -f6)"
    REPO_DIR="$repo_dir"

    local actual
    actual="$(g rev-parse --abbrev-ref HEAD)"
    if [[ "$actual" != "$branch" ]]; then
        log "El checkout está en '$actual', no en '$branch' — no se actualiza."
        return 0
    fi

    if [[ -n "$(g status --porcelain --untracked-files=no)" ]]; then
        log "Hay cambios locales sin commit en $repo_dir — no se actualiza."
        return 0
    fi

    if ! timeout 45 runuser -u "$DUENO" -- env HOME="$DUENO_HOME" GIT_TERMINAL_PROMPT=0 \
            git -C "$repo_dir" fetch --quiet origin "$branch"; then
        log "Sin conexión con GitHub — arranca con la versión instalada."
        return 0
    fi

    local local_rev remote_rev
    local_rev="$(g rev-parse HEAD)"
    remote_rev="$(g rev-parse "origin/$branch")"

    if [[ "$local_rev" == "$remote_rev" ]]; then
        log "Ya está en la última versión (${local_rev:0:7})."
        return 0
    fi

    if ! g merge-base --is-ancestor "$local_rev" "$remote_rev"; then
        log "origin/$branch no es descendiente de HEAD (¿force-push?) — no se actualiza."
        return 0
    fi

    if [[ "${REQUIRE_CI:-1}" == "1" ]]; then
        local estado
        estado="$(estado_ci "$remote_rev")"
        if [[ "$estado" != "ok" ]]; then
            log "CI de ${remote_rev:0:7}: $estado — se mantiene ${local_rev:0:7}."
            return 0
        fi
    fi

    if [[ "$(g config --bool --get biblioteca.verificarFirmas || echo false)" == "true" ]]; then
        if ! g verify-commit "$remote_rev" >/dev/null 2>&1; then
            log "El commit ${remote_rev:0:7} no tiene una firma válida — no se actualiza."
            return 0
        fi
    fi

    log "Actualizando ${local_rev:0:7} -> ${remote_rev:0:7}"
    g merge --ff-only --quiet "origin/$branch"

    if "$script_dir/instalar_linux.sh" --solo-codigo </dev/null; then
        log "Instalado $(g log -1 --format='%h %s')"
        return 0
    fi

    log "ERROR instalando ${remote_rev:0:7} — vuelvo a ${local_rev:0:7}."
    g reset --hard --quiet "$local_rev"
    if "$script_dir/instalar_linux.sh" --solo-codigo </dev/null; then
        log "Rollback OK: sigue ${local_rev:0:7}."
    else
        log "ERROR CRÍTICO: el rollback tampoco se pudo instalar. Revisar a mano."
    fi
    return 0
}

log() { echo "[kiosko-actualizar $(date '+%F %T')] $*"; }

# git como el dueño del checkout: root no debe operar el repo de otro usuario
# (git lo rechaza por "dubious ownership" y dejaría archivos de root dentro).
g() {
    runuser -u "$DUENO" -- env HOME="$DUENO_HOME" GIT_TERMINAL_PROMPT=0 git -C "$REPO_DIR" "$@"
}

# Imprime: ok | pendiente | fallido | sin-ci | error-api
estado_ci() {
    local sha="$1" url slug
    url="$(g remote get-url origin)"
    slug="$(sed -E 's#^.*github\.com[:/]+##; s#\.git$##' <<<"$url")"

    local -a auth=()
    [[ -n "${GITHUB_TOKEN:-}" ]] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")

    local json
    json="$(curl -fsSL --max-time 20 "${auth[@]}" \
        -H "Accept: application/vnd.github+json" \
        "https://api.github.com/repos/$slug/commits/$sha/check-runs?per_page=100")" \
        || { echo error-api; return 0; }

    python3 -c '
import json, sys
# Solo el run más reciente de cada job (los re-runs y las corridas
# programadas dejan varios), sin los de Dependabot, que GitHub también
# cuelga del commit pero no son el CI del código.
ultimos = {}
for r in json.load(sys.stdin).get("check_runs", []):
    if "dependabot" in r["name"].lower():
        continue
    if r["name"] not in ultimos or r["id"] > ultimos[r["name"]]["id"]:
        ultimos[r["name"]] = r
runs = list(ultimos.values())
if not runs:
    print("sin-ci")
elif any(r["status"] != "completed" for r in runs):
    print("pendiente")
elif all(r["conclusion"] in ("success", "skipped", "neutral") for r in runs):
    print("ok")
else:
    print("fallido")
' <<<"$json"
}

main "$@"
