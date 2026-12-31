"""Local enrollment and separate, two-factor sessions for rule administrators."""
from contextlib import closing
import hashlib
import hmac
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import uuid

from fastapi.responses import JSONResponse

import site_config


LIFETIME = 30 * 60
WINDOW = 60
MAX_ATTEMPTS = 5


def _name(value):
    value = unicodedata.normalize('NFKC', value.strip())
    if not re.fullmatch(r'[\w.-]{1,64}', value):
        raise ValueError('个人账号须为 1 到 64 个字母、汉字、数字、下划线、点或短横线。')
    return value


def _password(value, salt):
    return hashlib.scrypt(value.encode('utf-8'), salt=salt, n=2**17, r=8, p=1,
                          dklen=32, maxmem=256 * 1024 * 1024)


def _dpapi(data, *, protect):
    """Windows CurrentUser DPAPI. Never pass a TOTP seed to a child process."""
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
        raise OSError('无法使用当前 Windows 账户保护或读取管理员动态密钥。')
    try:
        return c.string_at(target.data, target.size)
    finally:
        c.memset(target.data, 0, target.size)
        c.windll.kernel32.LocalFree(c.c_void_p(target.data))


def _totp(seed, step):
    """RFC 6238, standard authenticator settings (SHA-1, 6 digits, 30s)."""
    mac = hmac.digest(seed, step.to_bytes(8, 'big'), 'sha1')
    start = mac[-1] & 15
    code = int.from_bytes(mac[start:start + 4], 'big') & 0x7fffffff
    return f'{code % 1000000:06d}'


def _match(seed, otp):
    current = int(time.time()) // 30
    matched = -1
    for step in range(current - 1, current + 2):
        if secrets.compare_digest(_totp(seed, step), otp):
            matched = step
    return matched


def _error(code, detail):
    return JSONResponse({'detail': detail}, status_code=code)


class RuleAuth:
    def __init__(self, state, *, production=None):
        self.production = site_config.PRODUCTION if production is None else production
        mode = 'production' if self.production else 'development'
        self.path = Path(state) / ('rule-auth-' + mode) / 'admins.sqlite3'
        self.cookie = 'term_rule_admin_' + mode
        self._lock = threading.Lock()
        self._checking = threading.Lock()  # Bound concurrent scrypt memory use.
        self._sessions = {}
        self._attempts = []

    def _db(self, *, create=False):
        if create:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        mode = 'rwc' if create else 'rw'
        db = sqlite3.connect(self.path.resolve().as_uri() + '?mode=' + mode, uri=True, timeout=3)
        db.row_factory = sqlite3.Row
        return closing(db)

    def create(self, username, password, seed, otp):
        """Called only by the local CLI after the user pairs an authenticator."""
        name = _name(username)
        if not 12 <= len(password) <= 128 or password.isspace():
            raise ValueError('密码须为 12 到 128 个字符，不能全为空格。')
        if len(seed) != 20 or not re.fullmatch('[0-9]{6}', otp) or (step := _match(seed, otp)) < 0:
            raise ValueError('动态码无效，请检查验证器和系统时间。未创建账号。')
        uid = uuid.uuid4().hex
        salt = secrets.token_bytes(16)
        verifier = _password(password, salt)
        sealed = _dpapi(seed, protect=True)
        if not secrets.compare_digest(seed, _dpapi(sealed, protect=False)):
            raise OSError('无法验证动态密钥的保存结果。')
        with self._db(create=True) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS admins (
                id TEXT PRIMARY KEY, username TEXT NOT NULL, normalized TEXT UNIQUE NOT NULL,
                salt BLOB NOT NULL, verifier BLOB NOT NULL, seed BLOB NOT NULL,
                last_step INTEGER NOT NULL, generation INTEGER NOT NULL DEFAULT 0
            )''')
            try:
                db.execute('''INSERT INTO admins (id,username,normalized,salt,verifier,seed,last_step)
                              VALUES (?,?,?,?,?,?,?)''',
                           (uid, name, name.casefold(), salt, verifier, sealed, step))
            except sqlite3.IntegrityError:
                raise ValueError('个人账号已存在。请勿共用他人账号。') from None
        return uid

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
        local = peer in ('127.0.0.1', 'testclient') and not getattr(request.state, 'remote', False)
        if request.url.scheme != 'https' and not local:
            return None
        key = getattr(request.state, 'console_key', '')
        if not local and not key:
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

    def _throttled(self, peer, name):
        with self._lock:
            now = time.monotonic()
            self._attempts = [entry for entry in self._attempts if entry[0] > now - WINDOW]
            if (len(self._attempts) >= 60 or
                    sum(ip == peer or account == name for _, ip, account in self._attempts) >= MAX_ATTEMPTS):
                return True
            self._attempts.append((now, peer, name))
            return False

    @staticmethod
    def _consume(db, row, otp):
        step = _match(_dpapi(row['seed'], protect=False), otp)
        if step < 0:
            return False
        # Atomically consume each time step once, even after logout or restart.
        updated = db.execute('''UPDATE admins SET last_step=?
                                WHERE id=? AND generation=? AND last_step<?''',
                             (step, row['id'], row['generation'], step))
        return updated.rowcount == 1

    def verify_otp(self, user, otp):
        """Require a fresh code from an already authenticated administrator."""
        if not isinstance(user, dict) or not isinstance(otp, str) or not re.fullmatch('[0-9]{6}', otp):
            return False
        uid = user.get('id')
        if not isinstance(uid, str) or self._throttled('confirm:' + uid, 'confirm:' + uid):
            return False
        try:
            with self._db() as db, db:
                row = db.execute('SELECT * FROM admins WHERE id=? AND username=?',
                                 (uid, user.get('username'))).fetchone()
                return row is not None and self._consume(db, row, otp)
        except (OSError, sqlite3.Error, ValueError):
            return False

    def _verify(self, name, password, otp):
        with self._db() as db, db:
            row = db.execute('SELECT * FROM admins WHERE normalized=?', (name,)).fetchone()
            # Do the same expensive work for an unknown username.
            actual = _password(password, row['salt'] if row else bytes(16))
            if not secrets.compare_digest(actual, row['verifier'] if row else bytes(32)) or not row:
                return None
            return row if self._consume(db, row, otp) else None

    def login(self, request, username, password, otp):
        binding = self._binding(request)
        if binding is None:
            return _error(403, '请通过安全连接访问管理员登录。')
        failed = _error(401, '账号、密码或动态码无效。已用过的动态码须等下一次刷新。')
        try:
            if not all(isinstance(s, str) for s in (username, password, otp)):
                return failed
            name = _name(username).casefold()
            if not 12 <= len(password) <= 128 or not re.fullmatch('[0-9]{6}', otp):
                return failed
            password.encode('utf-8')
        except ValueError:
            return failed
        if self._throttled(binding[0], name) or not self._checking.acquire(blocking=False):
            return _error(429, '登录尝试较多，请稍后重试。')
        try:
            if not self.path.is_file():
                return failed
            row = self._verify(name, password, otp)
        except (OSError, sqlite3.Error, ValueError, MemoryError):
            return _error(503, '管理员验证暂不可用，请联系部署负责人。')
        finally:
            self._checking.release()
        if not row:
            return failed
        sid = secrets.token_urlsafe(32)
        with self._lock:
            now = time.monotonic()
            self._sessions = {k: v for k, v in self._sessions.items() if v[1] > now}
            self._sessions.pop(request.cookies.get(self.cookie), None)
            self._sessions[sid] = (binding, now + LIFETIME, row['id'], row['generation'])
        response = JSONResponse(dict(ok=True, user=dict(id=row['id'], username=row['username'])))
        response.set_cookie(self.cookie, sid, max_age=LIFETIME, httponly=True,
                            samesite='strict', secure=request.url.scheme == 'https')
        return response

    def logout(self, request):
        with self._lock:
            self._sessions.pop(request.cookies.get(self.cookie), None)
        response = JSONResponse(dict(ok=True))
        response.delete_cookie(self.cookie, httponly=True, samesite='strict',
                               secure=request.url.scheme == 'https')
        return response
