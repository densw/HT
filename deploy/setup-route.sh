#!/bin/bash
# Register the private setup socket without replacing an existing site's proxy settings.
set -euo pipefail
app=/opt/clash-sub-api
conf=/etc/nginx/conf.d/clash-sub-public.conf
install -d -m755 "$app"
install -m644 app/setup.html app/entry.html templates/setup.nginx.conf "$app/"
if ! grep -Fq 'include /opt/clash-sub-api/setup.nginx.conf;' "$conf"; then
  cp -p "$conf" nginx.before
  python3 - "$conf" <<'PY'
import sys
from pathlib import Path
path=Path(sys.argv[1])
text=path.read_text()
anchor='    location ^~ /api/speed/ {'
if text.count(anchor)!=1 or '/setup/' in text:
    sys.exit('Unexpected nginx layout. No route changes made.')
path.write_text(text.replace(anchor,'    include /opt/clash-sub-api/setup.nginx.conf;\n'+anchor))
PY
fi
if ! nginx -t || ! systemctl reload nginx; then
  if [[ -f nginx.before ]]; then cp -p nginx.before "$conf"; fi
  exit 1
fi
