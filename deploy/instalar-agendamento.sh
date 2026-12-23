#!/usr/bin/env bash
# Instala o timer systemd de usuário (WSL com systemd habilitado).
# Desfazer: systemctl --user disable --now monitor-alerj.timer && rm ~/.config/systemd/user/monitor-alerj.*
set -euo pipefail
destino="$HOME/.config/systemd/user"
mkdir -p "$destino"
cp "$(dirname "$0")/monitor-alerj.service" "$(dirname "$0")/monitor-alerj.timer" "$destino/"
systemctl --user daemon-reload
systemctl --user enable --now monitor-alerj.timer
systemctl --user list-timers monitor-alerj.timer --no-pager
echo
echo "Atenção: no WSL o timer só dispara com a VM do WSL ligada."
echo "Para rodar mesmo sem terminal aberto, use também o Agendador de Tarefas do Windows (ver README)."
