#!/usr/bin/env bash
# Faz o Ubuntu (WSL) procurar versões novas a cada 5 minutos. Para desligar: bash entrega/agendar.sh --desligar
set -euo pipefail
pasta=$(cd "$(dirname "$0")" && pwd)
unidades=~/.config/systemd/user

if [ "${1:-}" = "--desligar" ]; then
  systemctl --user disable --now loja-aurora-entrega.timer
  echo "Verificação automática desligada. Os ambientes continuam no ar."
  exit 0
fi

mkdir -p "$unidades"
cat > "$unidades/loja-aurora-entrega.service" <<FIM
[Unit]
Description=Instala as versoes liberadas da Loja Aurora

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 "$pasta/entregar.py" verificar
FIM
cat > "$unidades/loja-aurora-entrega.timer" <<FIM
[Unit]
Description=Procura versoes novas da Loja Aurora a cada 5 minutos

[Timer]
OnStartupSec=2min
OnUnitInactiveSec=5min

[Install]
WantedBy=timers.target
FIM
systemctl --user daemon-reload
systemctl --user enable --now loja-aurora-entrega.timer
echo "Pronto. Para ver o que aconteceu: journalctl --user -u loja-aurora-entrega -n 50"
