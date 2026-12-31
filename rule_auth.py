"""Local access codes and server-side sessions for rule administrators."""
from contextlib import closing
import hashlib
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import uuid

from fastapi.responses import JSONResponse

from lan_code import ALPHABET, normalize_code
import site_config


LIFETIME = 8 * 3600
WINDOW = 60
MAX_ATTEMPTS = 5


def _name(value):
    value = unicodedata.normalize('NFKC', value.strip())
    if not re.fullmatch(r'[\w.-]{1,64}', value):
        raise ValueError('专属码备注须为 1 到 64 个字母、汉字、数字、下划线、点或短横线。')
    return value


def _dpapi(data, *, protect):
    """Windows CurrentUser DPAPI. Only the local launcher needs to decrypt a code."""
    import ctypes as c
    from ctypes import wintypes

    class Blob(c.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', c.c_void_p)]

    provider = c.WinDLL('crypt32', use_last_error=True)
    operation = provider.CryptProtectData if protect else provider.CryptUnprotectData
    raw = c.create_string_buffer(data)
    source = Blob(len(data), c.addressof(raw))
    target = Blob()
    # CRYPTPROTECT_UI_FORBIDDEN, no machine-wide key.
    if not operation(c.byref(source), None, None, None, None, 1, c.byref(target)):
        raise OSError('无法使用当前 Windows 账户保护或读取管理员专属码。')
    try:
        return c.string_at(target.data, target.size)
    finally:
        c.memset(target.data, 0, target.size)
        c.windll.kernel32.LocalFree(c.c_void_p(target.data))


def _digest(code):
    # Only random, server-generated 20-character codes are eligible.
    return hashlib.sha256(normalize_code(code).encode('ascii')).digest()


def _error(code, detail):
    return JSONResponse({'detail': detail}, status_code=code)


class RuleAuth:
    def __init__(self, state, *, production=None):
        self.production = site_config.PRODUCTION if production is None else production
        mode = 'production' if self.production else 'development'
        self.path = Path(state) / ('rule-auth-' + mode) / 'access.sqlite3'
        self.cookie = 'term_rule_admin_' + mode
        self._lock = threading.Lock()
        self._sessions = {}
        self._attempts = []

    def _db(self, *, create=False):
        if create:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        mode = 'rwc' if create else 'rw'
        db = sqlite3.connect(self.path.resolve().as_uri() + '?mode=' + mode, uri=True, timeout=3)
        db.row_factory = sqlite3.Row
        return closing(db)

    def issue(self, username, *, rotate=False):
        """Show or generate a code locally. Rotation preserves history but revokes sessions."""
        name = _name(username)
        key = name.casefold()
        with self._db(create=True) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('''CREATE TABLE IF NOT EXISTS admins (
                id TEXT PRIMARY KEY, username TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
                digest BLOB UNIQUE NOT NULL, sealed BLOB NOT NULL, generation INTEGER NOT NULL DEFAULT 0
            )''')
            row = db.execute('SELECT digest,sealed FROM admins WHERE normalized=?', (key,)).fetchone()
            if row and not rotate:
                code = _dpapi(row['sealed'], protect=False).decode('ascii')
                if not secrets.compare_digest(_digest(code), row['digest']):
                    raise ValueError('无法核对专属码。')
                return code
            if rotate and not row:
                raise ValueError('没有找到指定专属码。')
            code = '-'.join(''.join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(5))
            sealed = _dpapi(code.encode('ascii'), protect=True)
            if row:
                db.execute('UPDATE admins SET digest=?,sealed=?,generation=generation+1 WHERE normalized=?',
                           (_digest(code), sealed, key))
            else:
                db.execute('INSERT INTO admins(id,username,normalized,digest,sealed) VALUES (?,?,?,?,?)',
                           (uuid.uuid4().hex, name, key, _digest(code), sealed))
            return code

    def revoke(self, username):
        with self._db() as db, db:
            db.execute('PRAGMA secure_delete = ON')
            return db.execute('DELETE FROM admins WHERE normalized=?',
                              (_name(username).casefold(),)).rowcount

    def logout_all(self, username=None):
        with self._db() as db, db:
            query = 'UPDATE admins SET generation=generation+1'
            if username is None:
                return db.execute(query).rowcount
            return db.execute(query + ' WHERE normalized=?', (_name(username).casefold(),)).rowcount

    def _binding(self, request):
        if not request.client:
            return None
        peer = request.client.host
        # Only the gateway can mark a peer as an allowed office device.
        remote = getattr(request.state, 'remote', False)
        key = getattr(request.state, 'console_key', '')
        if remote and not key:
            return None
        if not remote and peer not in ('127.0.0.1', 'testclient'):
            return None
        return (peer, request.url.scheme, key)

    def user(self, request):
        binding = self._binding(request)
        sid = request.cookies.get(self.cookie)
        if not sid or binding is None:
            return None
        with self._lock:
            record = self._sessions.get(sid)
            if not record or record[0] != binding:
                return None
            if record[1] <= time.monotonic():
                del self._sessions[sid]
                return None
        # Recheck the ID and generation on every call, including across CLI processes.
        try:
            with self._db() as db:
                row = db.execute('SELECT id,username FROM admins WHERE id=? AND generation=?',
                                 record[2:]).fetchone()
            return dict(row) if row else None
        except (OSError, sqlite3.Error):
            return None

    def login(self, request, code):
        binding = self._binding(request)
        if binding is None:
            return _error(403, '请从工作台入口登录。')
        peer = binding[0]
        with self._lock:
            now = time.monotonic()
            self._attempts = [entry for entry in self._attempts if entry[0] > now - WINDOW]
            if len(self._attempts) >= 60 or sum(ip == peer for _, ip in self._attempts) >= MAX_ATTEMPTS:
                return _error(429, '尝试次数较多，请一分钟后再试。')
            self._attempts.append((now, peer))
        failed = _error(401, '访问码不正确或已更换。')
        clean = normalize_code(code)
        if len(clean) != 20 or not self.path.is_file():
            return failed
        try:
            with self._db() as db:
                row = db.execute('SELECT id,generation FROM admins WHERE digest=?',
                                 (_digest(clean),)).fetchone()
        except (OSError, sqlite3.Error):
            return _error(503, '暂时无法核对访问码。')
        if not row:
            return failed
        sid = secrets.token_urlsafe(32)
        with self._lock:
            now = time.monotonic()
            self._attempts = [entry for entry in self._attempts if entry[1] != peer]
            self._sessions = {k: v for k, v in self._sessions.items() if v[1] > now}
            previous = request.cookies.get(self.cookie)
            if previous in self._sessions and self._sessions[previous][0][0] == peer:
                del self._sessions[previous]
            self._sessions[sid] = (binding, now + LIFETIME, row['id'], row['generation'])
        response = JSONResponse(dict(ok=True, admin=True))
        response.set_cookie(self.cookie, sid, max_age=LIFETIME, httponly=True,
                            samesite='strict', secure=request.url.scheme == 'https')
        return response

    def logout(self, request):
        with self._lock:
            sid = request.cookies.get(self.cookie)
            if sid in self._sessions and self._sessions[sid][0] == self._binding(request):
                del self._sessions[sid]
        response = JSONResponse(dict(ok=True))
        response.delete_cookie(self.cookie, httponly=True, samesite='strict',
                               secure=request.url.scheme == 'https')
        return response
