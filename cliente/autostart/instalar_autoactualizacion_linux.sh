#!/usr/bin/env bash
set -euo pipefail

# Instala biblioteca-kiosko-actualizar.service: en cada arranque de la PC,
# antes de la pantalla de login, corre autoactualizar_linux.sh (trae
# origin/main si el CI está en verde y lo instala en /opt). Requiere que el
# kiosko ya esté instalado con instalar_linux.sh.
#
#   sudo ./instalar_autoactualizacion_linux.sh
#   sudo ./instalar_autoactualizacion_linux.sh --desinstalar
#
# Logs del último arranque:  journalctl -b -u biblioteca-kiosko-actualizar
# Probar sin reiniciar:      sudo systemctl start biblioteca-kiosko-actualizar
#                            (OJO: si hay versión nueva reinicia el servicio
#                            y cierra la sesión activa del estudiante)

NOMBRE="biblioteca-kiosko-actualizar"
SERVICE_FILE="/etc/systemd/system/$NOMBRE.service"
ENV_FILE="/etc/$NOMBRE.env"

if [[ $EUID -ne 0 ]]; then
    echo "ERROR: ejecutalo con sudo: sudo $0 $*" >&2
    exit 1
fi

if [[ "${1:-}" == "--desinstalar" ]]; then
    systemctl disable "$NOMBRE" 2>/dev/null || true
    rm -f "$SERVICE_FILE"
    systemctl daemon-reload
    echo "Actualización automática al arranque desinstalada."
    exit 0
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
DUENO="$(stat -c %U "$REPO_DIR")"

[[ -f /etc/systemd/system/biblioteca-kiosko.service ]] \
    || { echo "ERROR: el kiosko no está instalado; corré antes sudo $SCRIPT_DIR/instalar_linux.sh" >&2; exit 1; }
[[ "$DUENO" != "root" ]] \
    || { echo "ERROR: el checkout $REPO_DIR es de root; tiene que ser de un usuario administrador." >&2; exit 1; }
for cmd in git curl python3 runuser; do
    command -v "$cmd" >/dev/null || { echo "ERROR: falta '$cmd'." >&2; exit 1; }
done

RAMA="$(runuser -u "$DUENO" -- git -C "$REPO_DIR" rev-parse --abbrev-ref HEAD)"
if [[ "$RAMA" != "main" ]]; then
    echo "AVISO: el checkout está en '$RAMA'; la actualización automática solo sigue 'main'."
    echo "       Cambialo con: git -C $REPO_DIR switch main"
fi

if [[ ! -f "$ENV_FILE" ]]; then
    cat >"$ENV_FILE" <<EOF
# Configuración de $NOMBRE (ver cliente/autostart/autoactualizar_linux.sh)
#UPDATE_BRANCH=main
#REQUIRE_CI=1
#GITHUB_TOKEN=
EOF
    chmod 600 "$ENV_FILE"
fi

cat >"$SERVICE_FILE" <<EOF
# Generado por autostart/instalar_autoactualizacion_linux.sh.
[Unit]
Description=Biblioteca Kiosko — actualizar desde origin/main al arrancar
Wants=network-online.target
After=network-online.target
# Termina antes de la pantalla de login: el estudiante nunca ve el reinicio.
# (No se ordena contra biblioteca-kiosko.service porque instalar_linux.sh lo
# reinicia desde adentro de esta unidad y eso se trabaría esperándola.)
Before=display-manager.service

[Service]
Type=oneshot
EnvironmentFile=-$ENV_FILE
ExecStart=$SCRIPT_DIR/autoactualizar_linux.sh
# Sin red o con GitHub lento no debe demorar demasiado el arranque.
TimeoutStartSec=10min

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "$NOMBRE" >/dev/null

echo "Instalado: la PC se actualiza desde origin/main ($REPO_DIR) en cada arranque."
echo "  Logs:  journalctl -b -u $NOMBRE"
echo "  AVISO: root ejecuta scripts de $REPO_DIR al arrancar; ese checkout no debe"
echo "         ser escribible por la cuenta del estudiante."
