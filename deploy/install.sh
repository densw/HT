#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
[[ $EUID -eq 0 ]]
mode=$1
sid=${2:-}
if [[ $mode == dry-run ]]; then
  for script in deploy/*.sh; do bash -n "$script"; done
  PYTHONPATH=app python3 -m unittest discover -s tests -q
  python3 tests/smoke.py
  exit
fi
exec 9>/run/lock/hosthatch-deploy.lock
flock -n 9 || { echo "Deployment already running"; exit 1; }
app=/opt/clash-sub-api
snap=/var/lib/clash-sub-api/snapshot.json
if [[ "$mode" == check ]]; then
  python3 deploy/check.py
  exit
fi
if [[ "$mode" == init ]]; then
  bash deploy/bootstrap.sh
fi
test -s "$snap" || { echo "No snapshot. Run the installer on a clean VPS."; exit 1; }
test -f /etc/nginx/conf.d/clash-sub-public.conf
for account in hhmeter clashsub; do id "$account" >/dev/null; done
# The sandboxed admin cannot create the system credential secret on first save.
systemd-creds setup || { echo '无法初始化账单凭据存储，请检查 /var/lib/systemd 的可写性。' >&2; exit 1; }
install -d -m700 /etc/credstore.encrypted
install -d -o hhmeter -g hhmeter -m755 /var/lib/hosthatch-meter
python3 deploy/site.py "$sid"
python3 -m compileall -q app
PYTHONPATH=app python3 -m unittest discover -s tests -q
nginx -t
bash deploy/extra.sh
backup=$(mktemp -d /var/backups/hosthatch.XXXXXXXX)
echo "Backup $backup"
target=/etc/systemd/system
if [[ -d $app ]]; then cp -a "$app" "$backup/app"; fi
for f in templates/hosthatch-meter.* templates/clash-sub-api.service templates/ht-admin.service; do
  if [[ -f $target/${f##*/} ]]; then cp -a "$target/${f##*/}" "$backup/"; fi
done
rollback(){
  trap - ERR
  set +e
  if [[ -d "$backup/app" ]]; then
    cp -a "$backup/app/." "$app/"
    for unit in "$backup"/hosthatch-meter.* "$backup"/clash-sub-api.service "$backup"/ht-admin.service; do
      if [[ -f $unit ]]; then cp -a "$unit" "$target/"; fi
    done
    systemctl daemon-reload
    if [[ -f "$backup/ht-admin.service" ]]; then systemctl restart ht-admin; else systemctl disable --now ht-admin; fi
    systemctl restart clash-sub-api hosthatch-meter.path hosthatch-meter.timer
    echo "Restored $backup"
  fi
  exit 1
}
trap rollback ERR
install -d -m755 "$app" "$app/desktop"
install -m644 deploy/wizard.py app/*.py app/*.html app/*.png app/site.json "$app/"
bash deploy/setup-route.sh
install -m644 desktop/Hosthatch-Tailscale.* "$app/desktop/"
python3 -B "$app/panel_access.py" init
if grep -q '"tail_pending": true' "$app/site.json"; then
  install -d -m755 "$target/ht-admin.service.d"
  printf '%s\n' '[Service]' 'ReadWritePaths=/etc/hosthatch-nodes /etc/ht-extra /opt/clash-sub-api' > "$target/ht-admin.service.d/enroll.conf"
fi
install -m644 templates/ht-admin.service templates/hosthatch-meter.* "$target/"
if [[ ! -e $target/clash-sub-api.service ]]; then install -m644 templates/clash-sub-api.service "$target/"; fi
systemctl daemon-reload
systemctl enable ht-admin.service
systemctl restart ht-admin.service
systemctl enable --now clash-sub-api.service hosthatch-meter.timer hosthatch-meter.path
systemctl restart clash-sub-api.service hosthatch-meter.path hosthatch-meter.timer
python3 deploy/check.py
trap - ERR
echo "Deployment verified."
