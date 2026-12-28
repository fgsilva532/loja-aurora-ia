#!/usr/bin/env bash
# Makes Ubuntu (WSL) look for new versions every 5 minutes. To turn it off: bash delivery/schedule.sh --off
set -euo pipefail
folder=$(cd "$(dirname "$0")" && pwd)
units=~/.config/systemd/user

if [ "${1:-}" = "--off" ]; then
  systemctl --user disable --now loja-aurora-delivery.timer
  echo "Automatic check turned off. The environments are still running."
  exit 0
fi

mkdir -p "$units"
cat > "$units/loja-aurora-delivery.service" <<END
[Unit]
Description=Installs the released versions of Aurora AI Store

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 "$folder/deliver.py" check
END
cat > "$units/loja-aurora-delivery.timer" <<END
[Unit]
Description=Looks for new versions of Aurora AI Store every 5 minutes

[Timer]
OnStartupSec=2min
OnUnitInactiveSec=5min

[Install]
WantedBy=timers.target
END
systemctl --user daemon-reload
systemctl --user enable --now loja-aurora-delivery.timer
echo "Done. To see what happened: journalctl --user -u loja-aurora-delivery -n 50"
