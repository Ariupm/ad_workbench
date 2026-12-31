"""Synthetic rule admin accounts in private temporary directories only."""
from http.cookies import SimpleCookie
import io
import json
import os
from pathlib import Path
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
        if os.name != 'nt' or self._testMethodName != 'test_storage_and_session':
            self.enterContext(patch.object(auth, '_dpapi', lambda value, protect: value[::-1]))
        self.code = self.auth.issue(self.name)

    def test_storage_and_session(self):
        self.assertEqual(len(self.code.replace('-', '')), 20)
        self.assertEqual(self.code, self.auth.issue(self.name.lower()))
        raw = self.auth.path.read_bytes()
        self.assertNotIn(self.code.encode(), raw)
        self.assertNotIn(self.code.replace('-', '').encode(), raw)
        response = self.auth.login(request(), self.code.lower().replace('-', ' '))
        self.assertEqual(json.loads(response.body), {'ok': True, 'admin': True})
        self.assertNotIn(self.code, response.headers['set-cookie'])
        req = request(cookie(response))
        self.assertEqual(self.auth.user(req)['username'], self.name)
        self.clock.monotonic.return_value += auth.LIFETIME
        self.assertIsNone(self.auth.user(req))

    def test_invalid_codes_and_rate_limit(self):
        for bad in [None, {}, '???', 'Ａ' * 20, '2' * 12]:
            self.assertEqual(self.auth.login(request(), bad).status_code, 401)
        self.assertEqual(self.auth.login(request(), self.code).status_code, 429)
        self.clock.monotonic.return_value += auth.WINDOW + 1
        self.assertEqual(self.auth.login(request(), self.code).status_code, 200)

    def test_lan_requires_current_gateway_session_and_honors_scheme(self):
        lan = dict(peer='192.168.0.3', remote=True)
        self.assertEqual(self.auth.login(request(key='', **lan), self.code).status_code, 403)
        self.assertEqual(self.auth.login(request(peer=lan['peer']), self.code).status_code, 403)
        self.assertEqual(self.auth.login(request(**lan), self.code).status_code, 200)
        lan['scheme'] = 'https'
        self.assertEqual(self.auth.login(request(key='', **lan), self.code).status_code, 403)
        response = self.auth.login(request(**lan), self.code)
        self.assertIn('Secure', response.headers['set-cookie'])
        sid = cookie(response)
        self.assertIsNone(self.auth.user(request(sid, peer=lan['peer'], remote=True)))
        self.assertIsNotNone(self.auth.user(request(sid, **lan)))
        self.assertIsNone(self.auth.user(request(sid, key='other', **lan)))
        self.assertIsNone(self.auth.user(request(sid)))

    def test_environments_and_cli_revocation(self):
        other = auth.RuleAuth(self.state, production=True)
        self.assertNotEqual(other.cookie, self.auth.cookie)
        self.assertEqual(other.login(request(), self.code).status_code, 401)
        cli = auth.RuleAuth(self.state, production=False)
        req = request(cookie(self.auth.login(request(), self.code)))
        uid = self.auth.user(req)['id']
        self.assertEqual(cli.logout_all(self.name), 1)
        self.assertIsNone(self.auth.user(req))
        req = request(cookie(self.auth.login(request(), self.code)))
        self.assertEqual(cli.revoke(self.name), 1)
        self.assertIsNone(self.auth.user(req))
        new = cli.issue(self.name)
        self.assertNotEqual(self.code, new)
        self.assertNotEqual(uid, self.auth.user(request(cookie(self.auth.login(request(), new))))['id'])

    def test_rotation_preserves_identity_and_invalidates_sessions(self):
        req = request(cookie(self.auth.login(request(), self.code)))
        user = self.auth.user(req)
        new = self.auth.issue(self.name, rotate=True)
        self.assertIsNone(self.auth.user(req))
        self.assertEqual(self.auth.login(request(), self.code).status_code, 401)
        self.assertEqual(user, self.auth.user(request(cookie(self.auth.login(request(), new)))))
        self.assertEqual(new, self.auth.issue(self.name))

    def test_logout_clears_cookie_and_server_state(self):
        req = request(cookie(self.auth.login(request(), self.code)))
        self.assertIn('Max-Age=0', self.auth.logout(req).headers['set-cookie'])
        self.assertIsNone(self.auth.user(req))

    def test_cli_rejects_redirected_codes(self):
        with patch.object(rule_admin, 'ROOT', self.state), patch('sys.stdout', io.StringIO()) as out, \
                patch('sys.stderr', io.StringIO()):
            self.assertEqual(rule_admin.main(['show']), 1)
            self.assertNotIn(self.code, out.getvalue())


if __name__ == '__main__':
    unittest.main()
