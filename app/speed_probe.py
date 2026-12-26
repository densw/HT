"""Bounded, authenticated speed probes. No caller-supplied destinations."""
import http.client
import json
import os
import threading
import time
from collections import deque

MIB = 1024 ** 2
SIZES = {'warm': 65536, 'small': 262144, 'send': 262144, 'download': 4 * MIB, 'upload': 2 * MIB}
SAMPLE = os.urandom(SIZES['download'])
GATE = threading.Lock()
RECENT = {'wan': deque(), 'local': deque()}
SLOTS = {'wan': threading.BoundedSemaphore(1), 'local': threading.BoundedSemaphore(3)}


def external(direction):
    down = direction == 'down'
    size = (8 if down else 4) * MIB
    conn = http.client.HTTPSConnection('speed.cloudflare.com', timeout=8)
    try:
        conn.connect()
        start = time.monotonic()
        if down:
            conn.request('GET', '/__down?bytes=' + str(size), headers={'Cache-Control':'no-cache'})
        else:
            conn.request('POST', '/__up', SAMPLE, {'Content-Type':'application/octet-stream'})
        res = conn.getresponse()
        body = res.read(size + 1 if down else 1024)
        seconds = time.monotonic() - start
        count = len(body) if down else int(res.getheader('cf-meta-upload-bytes', '0'))
        if res.status != 200 or count != size:
            raise ValueError('Incomplete sample')
        return {'bytes': count, 'seconds': seconds, 'mbps': round(count * 8 / seconds / 1e6, 2)}
    finally:
        conn.close()


def handle(handler):
    action = handler.path[len('/api/speed/'):]
    if action not in (*SIZES, 'wan-down', 'wan-up'):
        return handler.respond(404, {'error':'Unknown test'})
    try:
        length = int(handler.headers.get('Content-Length', '0'))
    except ValueError:
        length = -1
    if length != (SIZES['upload'] if action == 'upload' else 262144 if action == 'send' else 0):
        return handler.respond(400, {'error':'Invalid sample size'})
    kind = 'wan' if action.startswith('wan-') else 'local'
    with GATE:
        now = time.monotonic()
        history = RECENT[kind]
        while history and history[0] <= now - 60:
            history.popleft()
        if len(history) >= (10 if kind == 'wan' else 40) or not SLOTS[kind].acquire(False):
            return handler.respond(429, {'error':'Busy'})
        history.append(now)
    try:
        if kind == 'wan':
            try:
                result = external(action[4:])
            except (OSError, ValueError, http.client.HTTPException):
                return handler.respond(502, {'error':'External test failed'})
            return handler.respond(200, result)
        if action in ('send', 'upload'):
            handler.connection.settimeout(15)
            count = len(handler.rfile.read(length))
            return handler.respond(200 if count == length else 400, {'bytes':count})
        return handler.respond(200, SAMPLE[:SIZES[action]], 'application/octet-stream')
    finally:
        SLOTS[kind].release()
