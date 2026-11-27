"""共享访问码，仅在服务端读取；SQLite限制同一码的连续猜测。"""
import hashlib
import hmac
import os
import time
from config import setting

def configured_code():
    value=setting('VUI_ACCESS_CODE')
    if len(value)<12:raise ValueError('请在服务端设置至少12位的 VUI_ACCESS_CODE，当前未开放访问')
    return value

def code_tag():
    return hashlib.sha256(configured_code().encode()).hexdigest()

def authenticate(candidate,store):
    tag=code_tag();now=time.time()
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT failures,blocked_until FROM login_attempts WHERE bucket=?',(tag,)).fetchone()
        failures,until=row or (0,0)
        if until>now:
            store.record_access(c,'blocked')
            return False,'连续尝试过多，请稍后再试'
        if hmac.compare_digest(str(candidate).encode(),configured_code().encode()):
            c.execute('DELETE FROM login_attempts WHERE bucket=?',(tag,))
            store.record_access(c,'success')
            return True,''
        failures=failures+1 if until==0 else 1
        c.execute('INSERT INTO login_attempts VALUES(?,?,?) ON CONFLICT(bucket) DO UPDATE SET failures=excluded.failures,blocked_until=excluded.blocked_until',
            (tag,failures,now+60 if failures>=5 else 0))
        store.record_access(c,'failed')
    return False,'访问码不正确'
