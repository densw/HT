#!/bin/bash
set -euo pipefail
umask 077
pending=/var/lib/ht-setup-pending
if [[ ! -f $pending ]]; then
  source /etc/os-release
  [[ $ID == ubuntu && $VERSION_ID == 24.04 && $(uname -m) == x86_64 ]] || { echo "Requires Ubuntu 24.04 amd64"; exit 1; }
  for path in /var/lib/clash-sub-api /etc/nginx/conf.d/hh-acme.conf /opt/hh-certbot /etc/letsencrypt/live/hosthatch-ip /etc/hosthatch-nodes /etc/nginx/conf.d/clash-sub-public.conf /opt/clash-sub-api /etc/credstore.encrypted/hosthatch /etc/systemd/system/clash-sub-api.service /opt/hh-nodes; do
    [[ ! -e $path ]] || { echo "Existing $path. Refusing fresh install."; exit 1; }
  done
  if ss -Hlnut | awk '{print $5}' | grep -E ':(80|443|8443|8444|10443|10444|10445|10446|18797|2222)$' >/dev/null; then
    echo "Required ports in use. Use a clean VPS."; exit 1
  fi
  for account in hh-forward hh-node hhmeter clashsub; do
    if id "$account" &>/dev/null; then echo "Existing $account. Refusing fresh install."; exit 1; fi
  done
  echo "New Ubuntu deployment: install nginx, Python YAML, OpenSSH, Tailscale and Certbot; request a short-lived IP certificate."
  echo 'Review the subscriber agreement at https://letsencrypt.org/repository/'
  read -r -p 'Accept the ACME terms and start? [yes/no] ' agree
  [[ $agree == yes ]]
  export DEBIAN_FRONTEND=noninteractive
  umask 022
  apt-get update -qq
  apt-get install -y iproute2 nginx python3-yaml openssh-server curl ca-certificates openssl python3-venv
  if ! command -v tailscale >/dev/null; then
    curl -fsSL https://pkgs.tailscale.com/stable/ubuntu/noble.noarmor.gpg -o /usr/share/keyrings/tailscale-archive-keyring.gpg
    curl -fsSL https://pkgs.tailscale.com/stable/ubuntu/noble.tailscale-keyring.list -o /etc/apt/sources.list.d/tailscale.list
    apt-get update -qq
    apt-get install -y tailscale
  fi
  systemctl enable --now tailscaled nginx
  python3 -m venv /opt/hh-certbot
  /opt/hh-certbot/bin/pip install -q certbot==5.9.0
  umask 077
  touch "$pending"
fi
[[ ! -e /var/lib/clash-sub-api/snapshot.json ]]
python3 deploy/prepare.py preflight
ip=$(cat public4)
install -d -m755 /var/lib/hh-acme
echo "server { listen 80; server_name $ip; location /.well-known/acme-challenge/ { root /var/lib/hh-acme; } location / { return 404; } }" > /etc/nginx/conf.d/hh-acme.conf
nginx -t
systemctl reload nginx
umask 022
/opt/hh-certbot/bin/certbot certonly --keep-until-expiring --non-interactive --agree-tos --register-unsafely-without-email --webroot -w /var/lib/hh-acme --preferred-challenges http --required-profile shortlived --cert-name hosthatch-ip --ip-address "$ip"
umask 077
install -m644 nginx.conf /etc/nginx/conf.d/clash-sub-public.conf
bash deploy/setup-route.sh
python3 deploy/wizard.py fresh
python3 deploy/prepare.py generate
rm -f "$pending"
for name in hh-forward hh-node hhmeter clashsub; do
  useradd -r -M -U -d /nonexistent -s /usr/sbin/nologin "$name"
done
install -d -m755 /opt/hh-nodes /etc/hosthatch-nodes /opt/clash-sub-api
install -m755 binaries/* /opt/hh-nodes/
install -m640 -g hh-node generated/{server.key,server.crt,hy4.yaml,hy6.yaml,reality.json} /etc/hosthatch-nodes/
install -m600 generated/{host,sshd_config} /etc/hosthatch-nodes/
install -m640 -g hh-forward generated/authorized_keys /etc/hosthatch-nodes/
install -d -m750 -g clashsub /var/lib/clash-sub-api
install -d -m700 /etc/credstore.encrypted
install -m600 meter.cred /etc/credstore.encrypted/hosthatch
install -m644 app/*.py app/site.json /opt/clash-sub-api/
install -m644 templates/hh-* templates/hosthatch-meter.service /etc/systemd/system/
install -d -m755 /run/sshd
/usr/sbin/sshd -t -f /etc/hosthatch-nodes/sshd_config
install -m640 -g clashsub generated/snapshot.json /var/lib/clash-sub-api/
python3 - <<'PY'
import json,pathlib
p=pathlib.Path('/var/lib/clash-sub-api/snapshot.json')
t=json.loads(p.read_text())['token']
url='https://'+pathlib.Path('public4').read_text()+':8443'
p.with_name('links.txt').write_text(url+'/?token='+t+'\n'+url+'/subscription?client=public&token='+t+'\n'+url+'/subscription?client=tail&token='+t+'\n'+url+'/subscription?token='+t+'\n')
PY
echo "Private panel and subscription URLs: /var/lib/clash-sub-api/links.txt (root only)"
systemctl daemon-reload
systemctl enable --now hh-reality.service hh-hy@4.service hh-hy@6.service hh-forward.service hh-cert.timer
systemctl start hosthatch-meter.service
systemctl is-active hh-reality.service hh-hy@4.service hh-hy@6.service hh-forward.service
