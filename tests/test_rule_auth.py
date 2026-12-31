"""Synthetic rule admin accounts in private temporary directories only."""
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
import io
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

from starlette.requests import Request

import rule_auth as auth
from tools import rule_admin


def request(sid='', *, peer='127.0.0.1', scheme='http', key='example', remote=False):
    headers = [(b'host', b'localhost:8880')]
    if sid:
        headers.append((b'cookie', sid.encode()))
    return Request({'type': 'http', 'method': 'POST', 'path': '/', 'scheme': scheme,
                    'client': (peer, 1234), 'headers': headers,
                    'state': {'remote': remote, 'console_key': key}})


def cookie(response):
    value = SimpleCookie(response.headers['set-cookie'])
    return next(iter(value.values())).OutputString().split(';')[0]


class TestRuleAuth(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.auth = auth.RuleAuth(self.state, production=False)
        self.clock = self.enterContext(patch.object(auth, 'time'))
        self.clock.time.return_value = 1_650_000_000
        self.clock.monotonic.return_value = 500
        self.name = '样例.Operator'
        self.password = secrets.token_urlsafe(20)
        self.seed = secrets.token_bytes(20)
        if os.name != 'nt':
            self.enterContext(patch.object(auth, '_dpapi', lambda value, protect: value[::-1]))
        if self._testMethodName != 'test_storage_and_session':
            scrypt = auth.hashlib.scrypt
            self.enterContext(patch.object(auth.hashlib, 'scrypt', side_effect=lambda *a, **kw:
                                         scrypt(*a, **dict(kw, n=1024))))

    def otp(self, offset=0):
        return auth._totp(self.seed, self.clock.time() // 30 + offset)

    def create(self):
        self.uid = self.auth.create(self.name, self.password, self.seed, self.otp())
        self.clock.time.return_value += 30
        self.identity = dict(id=self.uid, username=self.name)

    def login(self, req=None, **overrides):
        fields = dict(username=self.name.lower(), password=self.password, otp=self.otp())
        return self.auth.login(req or request(), **dict(fields, **overrides))

    def test_totp_reference_vectors(self):
        seed = b'12345678901234567890'
        for second, code in [(59, '287082'), (1111111109, '081804'),
                             (1111111111, '050471'), (1234567890, '005924')]:
            self.assertEqual(auth._totp(seed, second // 30), code)

    def test_storage_and_session(self):
        self.create()
        saved = self.auth.path.read_bytes()
        self.assertNotIn(self.password.encode(), saved)
        self.assertNotIn(self.seed, saved)
        result = self.login()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(json.loads(result.body), dict(ok=True, user=self.identity))
        self.assertIn('HttpOnly', result.headers['set-cookie'])
        self.assertIn('SameSite=strict', result.headers['set-cookie'])
        self.assertNotIn('Secure', result.headers['set-cookie'])
        sid = cookie(result)
        self.assertEqual(self.auth.user(request(sid)), self.identity)
        self.assertIsNone(self.auth.user(request(sid, key='other')))
        self.assertIsNone(self.auth.user(request(sid, peer='192.168.2.2')))
        self.assertIsNone(auth.RuleAuth(self.state).user(request(sid)))
        self.clock.monotonic.return_value += auth.LIFETIME
        self.assertIsNone(self.auth.user(request(sid)))

    def test_must_enroll_and_use_both_factors(self):
        self.assertEqual(self.login().status_code, 401)
        self.assertFalse(self.auth.path.exists())
        with self.assertRaises(ValueError):
            self.auth.create(self.name, self.password, self.seed, 'invalid')
        with self.assertRaises(ValueError):
            self.auth.create(self.name, 'short', self.seed, self.otp())
        self.create()
        with self.assertRaises(ValueError):
            self.auth.create(self.name.lower(), self.password, self.seed, self.otp())
        for field in [dict(username='other'), dict(password='invalid password'),
                      dict(otp=self.otp(-1)), dict(otp='123'), dict(otp=123456)]:
            self.assertEqual(self.login(**field).status_code, 401)
        self.assertEqual(self.login().status_code, 200)

    def test_atomic_otp_enrollment_login_confirmation_replay(self):
        self.create()
        result = self.login()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.login().status_code, 401)
        self.assertFalse(self.auth.verify_otp(self.identity, self.otp()))
        self.clock.time.return_value += 30
        code = self.otp()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: auth.RuleAuth(self.state).verify_otp(self.identity, code),
                                    range(2)))
        self.assertEqual(sum(results), 1)
        self.assertEqual(self.login().status_code, 401)
        self.assertFalse(self.auth.verify_otp(None, code))

    def test_rate_limit_by_peer_and_person(self):
        self.create()
        for n in range(auth.MAX_ATTEMPTS):
            req = request(peer=f'192.168.2.{n+1}', scheme='https', remote=True)
            self.assertEqual(self.login(req, password='invalid password').status_code, 401)
            self.assertFalse(self.auth.verify_otp(self.identity, self.otp(-1)))
        self.assertEqual(self.login().status_code, 429)
        self.assertFalse(self.auth.verify_otp(self.identity, self.otp()))
        self.clock.monotonic.return_value += auth.WINDOW
        for n in range(auth.MAX_ATTEMPTS):
            self.assertEqual(self.login(username=f'other{n}').status_code, 401)
        self.assertEqual(self.login().status_code, 429)
        self.clock.monotonic.return_value += auth.WINDOW
        self.assertEqual(self.login().status_code, 200)

    def test_lan_requires_https_and_current_gateway_session(self):
        self.create()
        peer = '192.168.2.30'
        self.assertEqual(self.login(request(remote=True)).status_code, 403)
        self.assertEqual(self.login(request(peer=peer)).status_code, 403)
        self.assertEqual(self.login(request(peer=peer, scheme='https', key='')).status_code, 403)
        result = self.login(request(peer=peer, scheme='https', remote=True))
        self.assertIn('Secure', result.headers['set-cookie'])
        sid = cookie(result)
        self.assertEqual(self.auth.user(request(sid, peer=peer, scheme='https')), self.identity)
        self.assertIsNone(self.auth.user(request(sid, peer=peer, scheme='https', key='replacement')))
        self.assertIsNone(self.auth.user(request(sid, peer=peer)))
        self.assertIsNone(self.auth.user(request(sid, peer='192.168.2.31', scheme='https')))

    def test_environments_and_cli_revocation(self):
        self.create()
        prod = auth.RuleAuth(self.state, production=True)
        self.assertNotEqual(prod.path, self.auth.path)
        self.assertNotEqual(prod.cookie, self.auth.cookie)
        self.assertEqual(prod.login(request(), self.name, self.password, self.otp()).status_code, 401)
        other = auth.RuleAuth(self.state)
        current = request(cookie(self.login()))
        self.assertEqual(other.logout_all(self.name), 1)
        self.assertIsNone(self.auth.user(current))
        self.clock.time.return_value += 30
        current = request(cookie(self.login()))
        self.assertEqual(other.logout_all(), 1)
        self.assertIsNone(self.auth.user(current))
        self.clock.time.return_value += 30
        current = request(cookie(self.login()))
        self.assertEqual(other.revoke(self.name), 1)
        self.assertIsNone(self.auth.user(current))
        original = self.uid
        self.create()
        self.assertNotEqual(self.uid, original)
        self.assertIsNone(self.auth.user(current))

    def test_logout_clears_cookie_and_server_state(self):
        self.create()
        current = request(cookie(self.login()))
        self.assertIn('Max-Age=0', self.auth.logout(current).headers['set-cookie'])
        self.assertIsNone(self.auth.user(current))

    def test_cli_rejects_redirected_enrollment(self):
        with patch('sys.stdin', io.StringIO(self.password)), self.assertRaises(ValueError):
            rule_admin.enroll(self.auth, self.name)
        self.assertFalse(self.auth.path.exists())


if __name__ == '__main__':
    unittest.main()
