import json,os,re,time
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from hosthatch_traffic import get_traffic

def amount(s):
    m=re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*([KMGTPE]?)(i?)B',s,re.I)
    if not m:
        raise ValueError()
    return int(Decimal(m[1])*(1024 if m[3] else 1000)**' KMGTPE'.index(m[2].upper() or ' '))

def main():
    path=Path(os.environ['STATE_DIRECTORY'])/'usage.json'
    try:
        data=json.loads(path.read_text())
    except (OSError,ValueError):
        data={}
    try:
        cookie=(Path(os.environ['CREDENTIALS_DIRECTORY'])/'hosthatch').read_text().strip()
        values=get_traffic(json.loads(Path(__file__).with_name('site.json').read_text())['server_id'],cookie=cookie,timeout=25)
        used,total=map(amount,(values['used'],values['total']))
        if total<=0:
            raise ValueError()
        data=dict(values,used_bytes=used,total_bytes=total,success_at=int(time.time()),error=None)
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
