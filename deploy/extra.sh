#!/bin/bash
set -euo pipefail
umask 077
conf=/etc/ht-extra
client=/var/lib/clash-sub-api/extra.json
unit=/etc/systemd/system/ht-extra.service
core=/opt/ht-extra/mihomo
if [[ ! -e $conf && ! -e $client && ! -e $unit && ! -e /opt/ht-extra ]]; then
    if ss -Hlnut | awk '{print $5}' | grep -E ':(10443|10444|10445|10446)$' >/dev/null; then
        echo "Additional ports already used, leaving existing services intact." >&2
        exit 1
    fi
    if id ht-extra >/dev/null 2>&1; then echo 'Existing ht-extra user'; exit 1; fi
    source_core=/opt/hh-nodes/mihomo
    if [[ ! -x $source_core ]]; then source_core=/usr/local/lib/xray-reality/mihomo; fi
    test -x "$source_core"
    python3 deploy/extra.py "$source_core"
    useradd -r -M -U -d /nonexistent -s /usr/sbin/nologin ht-extra
    install -d -m755 /opt/ht-extra
    install -d -m750 -g ht-extra "$conf"
    install -m755 "$source_core" "$core"
    install -m640 -g ht-extra extra/server.json "$conf/"
    install -m640 -g clashsub extra/extra.json "$client"
    install -m644 templates/ht-extra.service "$unit"
    systemctl daemon-reload
fi
test -s "$conf/server.json" && test -s "$client" && test -x "$core" || exit 1
systemctl enable --now ht-extra.service
python3 deploy/listening.py
