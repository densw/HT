import json,os,re,time
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from hosthatch_api import read

def amount(s):
    m=re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*([KMGTPE]?)(i?)B',s,re.I)
    if not m:
        raise ValueError()
    return int(Decimal(m[1])*(1024 if m[3] else 1000)**' KMGTPE'.index(m[2].upper() or ' '))

def main():
    path=Path(os.environ['STATE_DIRECTORY'])/'usage.json'
    credentials = os.environ.get('CREDENTIALS_DIRECTORY')
    if not credentials or not (Path(credentials)/'hosthatch').exists():
        return 0
    try:
        data=json.loads(path.read_text())
    except (OSError,ValueError):
        data={}
    try:
        secret = (Path(credentials)/'hosthatch').read_text().strip()
        site = json.loads(Path(__file__).with_name('site.json').read_text())
        if secret.startswith('{'):
            cred = json.loads(secret)
            ip = cred.get('billing_ip',site['public4'])
            target = dict(billing_ip=ip, billing_id=cred['id'], billing_project=cred['project'])
            if any(k in data and data[k] != v for k,v in target.items()):
                data = {}
            values = read(cred, ip)
            values.update(target)
        else:
            # Existing installations retain their collector until a verified migration.
            from hosthatch_traffic import get_traffic
            values = get_traffic(site['server_id'], cookie=secret, timeout=25)
            values.update(used_bytes=amount(values['used']), total_bytes=amount(values['total']))
            if values['total_bytes'] <= 0:
                raise ValueError()
        data = dict(values, success_at=int(time.time()), error=None)
    except Exception as e:
        data['error']='HTTP '+str(e.code) if isinstance(e,HTTPError) else type(e).__name__
    data['attempt_at']=int(time.time())
    tmp=path.with_suffix('.new')
    tmp.write_text(json.dumps(data))
    tmp.chmod(0o644)
    tmp.replace(path)
    print(json.dumps(data))
    return int(bool(data['error']))

if __name__=='__main__':
    raise SystemExit(main())
