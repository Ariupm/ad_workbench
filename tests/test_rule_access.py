"""Offline ASGI permission matrix using isolated, fictitious accounts and reports."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import engine
import rule_auth
import test_lan


PERSONAL = '/api/personal/'
DESK = '/api/rule-admin/'
MESSAGE = '模拟私有规则草案'


class TestRuleAccess(unittest.TestCase):
    def setUp(self):
        self.lan = test_lan.TestLan()
        self.addCleanup(self.lan.doCleanups)
        self.lan.setUp()
        self.addCleanup(self.lan.tearDown)
        self.site = self.lan.site
        self.local = self.lan.local
        self.desk = self.site.rule_desk
        self.addCleanup(self.desk.pool.shutdown)
        self.submit = self.enterContext(patch.object(self.desk.pool, 'submit'))
        (self.site.ROOT / 'static' / 'desk.mjs').write_text('/* private fixture */', encoding='utf-8')
        self.enterContext(patch.object(rule_auth, '_dpapi', lambda value, protect: value[::-1]))
        self.clock = self.enterContext(patch.object(rule_auth, 'time'))
        self.clock.monotonic.return_value = 500
        self.names = {}
        self.credentials = self.enroll('样例甲')

    def enroll(self, username):
        code = self.site.admin_auth.issue(username)
        self.names[code] = username
        return dict(code=code)

    def https_client(self):
        self.lan.gateway.tls = True
        origin = f'https://{self.lan.server_ip}:{self.site.PORT}'
        return self.enterContext(TestClient(self.site.app, base_url=origin, headers={'Origin': origin},
                                            client=(self.lan.peer, 49152)))

    def denied(self, client, status=403):
        for path in ('state', 'desk.mjs'):
            with self.subTest(path=path):
                result = client.get(DESK + path)
                self.assertEqual(result.status_code, status)
                self.assertEqual(result.headers['cache-control'], 'no-store')
                self.assertNotIn('private fixture', result.text)
                self.assertNotIn(MESSAGE, result.text)
        for path, data in [('chat', dict(base=1, message=MESSAGE)), ('preview', dict(base=1, draft=1)),
                           ('confirm', dict(confirmed=True, token='x' * 32))]:
            with self.subTest(path=path):
                self.assertEqual(client.post(DESK + path, json=data).status_code, status)

    def personal_login(self, client, credentials=None):
        credentials = credentials or self.credentials
        result = client.post(PERSONAL + 'login', json=credentials)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn('HttpOnly', result.headers['set-cookie'])
        self.assertNotIn(credentials['code'], result.text)
        settings = client.get('/api/settings').json()
        self.assertEqual(settings['ruleAdmin'], self.names[credentials['code']])
        self.assertTrue(settings['canManageRules'])
        self.assertEqual(client.get(DESK + 'state').status_code, 200)
        self.assertIn('private fixture', client.get(DESK + 'desk.mjs').text)
        self.assertEqual(client.get('/static/desk.mjs').status_code, 404)
        return result

    def test_loopback_requires_personal_login_and_honors_logout(self):
        settings = self.local.get('/api/settings').json()
        self.assertTrue(settings['personalLogin'])
        self.assertFalse(settings['canManageRules'])
        self.assertIsNone(settings['ruleAdmin'])
        self.denied(self.local)
        for bad in [{'username': 'none', 'password': 'old'}, {'code': None}, {'code': 'Z'*19}]:
            result = self.local.post(PERSONAL + 'login', json=bad)
            self.assertEqual(result.status_code, 401)
            self.assertNotIn(self.credentials['code'], result.text)
        self.submit.assert_not_called()
        self.personal_login(self.local)
        result = self.local.post(PERSONAL + 'logout', json={})
        self.assertEqual(result.status_code, 200)
        self.assertIn('Max-Age=0', result.headers['set-cookie'])
        self.denied(self.local)
        self.assertFalse(self.local.get('/api/settings').json()['canManageRules'])

    def test_one_code_direct_lan_entry_and_revocation(self):
        client = self.https_client()
        result = client.post('/api/lan/login', json=self.credentials)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()['admin'])
        self.assertNotIn(self.credentials['code'], result.text)
        settings = client.get('/api/settings').json()
        self.assertTrue(settings['canManageRules'])
        self.assertFalse(settings['write'])
        client.headers['x-console-key'] = settings['token']
        self.assertEqual(client.get(DESK + 'state').status_code, 200)
        self.site.admin_auth.issue('样例甲', rotate=True)
        self.denied(client, 401)
        self.assertEqual(client.get('/api/settings').status_code, 401)
        self.assertEqual(client.post('/api/lan/login', json=self.credentials).status_code, 401)
        self.lan.login(client)
        self.denied(client)

    def test_development_ordinary_code_without_lan(self):
        self.lan.gateway.code = None
        self.lan.gateway.interface = None
        with patch.object(self.site.LanCodeStore, 'load', return_value='ABCD-EFGH-2345'):
            self.personal_login(self.local)
            result = self.local.post(PERSONAL + 'login', json={'code': 'abcd efgh 2345'})
            self.assertEqual(result.json(), {'ok': True})
            self.denied(self.local)

    def test_switching_to_ordinary_code_drops_access(self):
        self.personal_login(self.local)
        ordinary = {'code': self.lan.gateway.code}
        self.assertEqual(self.local.post(PERSONAL + 'login', json=ordinary).json(), {'ok': True})
        self.denied(self.local)
        client = self.https_client()
        self.assertTrue(client.post('/api/lan/login', json=self.credentials).json()['admin'])
        self.lan.login(client)
        self.denied(client)

    def test_same_code_on_two_lan_devices_has_independent_sessions(self):
        first = self.lan.remote
        second = self.lan.browser('192.168.29.32')
        for device in (first, second):
            result = device.post('/api/lan/login', json=self.credentials)
            self.assertTrue(result.json()['admin'])
            settings = device.get('/api/settings').json()
            self.assertTrue(settings['canManageRules'])
            self.assertFalse(settings['write'])
            device.headers['x-console-key'] = settings['token']
            self.assertEqual(device.get(DESK + 'desk.mjs').status_code, 200)
        self.assertNotEqual(first.headers['x-console-key'], second.headers['x-console-key'])
        self.assertEqual(first.post(DESK + 'chat', json=dict(base=1, message=MESSAGE)).status_code, 202)
        self.assertEqual(second.get(DESK + 'state').json()['turns'][0]['message'], MESSAGE)
        self.assertEqual(first.post('/api/lan/logout', json={}).status_code, 200)
        self.denied(first, 401)
        self.assertEqual(second.get(DESK + 'state').status_code, 200)
        self.site.admin_auth.issue('样例甲', rotate=True)
        self.denied(second, 401)

    def test_http_lan_ordinary_requires_admin_code_before_access(self):
        self.lan.control('enable')
        self.lan.login()
        client = self.lan.remote
        settings = client.get('/api/settings').json()
        self.assertTrue(settings['canAnalyze'])
        self.assertTrue(settings['personalLogin'])
        self.assertFalse(settings['canManageRules'])
        result = client.post(PERSONAL + 'login', json={'code':'invalid'},
                             headers={'X-Forwarded-Proto': 'https'})
        self.assertEqual(result.status_code, 401)
        self.denied(client)
        self.personal_login(client)
        self.submit.assert_not_called()

    def test_https_admin_can_analyze_but_cannot_write_ads_or_manage_lan(self):
        client = self.https_client()
        self.denied(client, 401)
        self.assertEqual(client.post(PERSONAL + 'login', json=self.credentials).status_code, 401)
        self.lan.login(client)
        self.denied(client)
        settings = client.get('/api/settings').json()
        self.assertTrue(settings['personalLogin'])
        self.assertFalse(settings['canAnalyze'])
        self.assertEqual(client.post('/api/analyze', json=self.lan.selection).status_code, 403)
        for header in [{'X-Console-Key': self.site.TOKEN}, {'Origin': 'https://example.invalid'}]:
            self.assertEqual(client.post(PERSONAL + 'login', json=self.credentials,
                                         headers=header).status_code, 403)
        result = self.personal_login(client)
        self.assertIn('Secure', result.headers['set-cookie'])
        settings = client.get('/api/settings').json()
        self.assertTrue(settings['canAnalyze'])
        self.assertFalse(settings['write'])
        self.assertEqual(client.post('/api/analyze', json=self.lan.selection).status_code, 200)
        self.lan.submit.assert_called_once()
        for path, body in [('lan/access', {'action': 'enable'}), ('lan/access', {'action': 'view'}),
                           ('negatives/confirm', {'token': 'example', 'confirmed': True}),
                           ('events/demo/refresh', {})]:
            self.assertEqual(client.post('/api/' + path, json=body).status_code, 403)
        preview = client.post('/api/negatives/preview', json=self.lan.pick).json()
        self.assertFalse(preview['allowed'])
        self.assertNotIn('token', preview)
        self.assertFalse(self.lan.gateway.allow_analysis)
        self.assertEqual(client.post(PERSONAL + 'logout', json={}).status_code, 200)
        self.denied(client)
        self.assertFalse(client.get('/api/settings').json()['canAnalyze'])
        self.assertEqual(client.post('/api/analyze', json=self.lan.selection).status_code, 403)

    def test_gateway_logout_invalidates_admin_cookie_even_after_new_shared_login(self):
        client = self.https_client()
        self.lan.login(client)
        self.personal_login(client)
        cookie = self.site.admin_auth.cookie
        value = client.cookies.get(cookie)
        self.assertEqual(client.post('/api/lan/logout', json={}).status_code, 200)
        self.denied(client, 401)
        self.lan.login(client)
        client.cookies.set(cookie, value, domain=self.lan.server_ip, path='/')
        self.denied(client)

    def test_private_chats_never_appear_in_reports_or_another_account(self):
        client = self.https_client()
        self.lan.login(client)
        self.personal_login(client)
        result = client.post(DESK + 'chat', json=dict(base=1, message=MESSAGE))
        self.assertEqual(result.status_code, 202)
        self.submit.assert_called_once()
        self.assertEqual(client.get(DESK + 'state').json()['turns'][0]['message'], MESSAGE)
        self.personal_login(self.local, self.enroll('样例乙'))
        self.assertEqual(self.local.get(DESK + 'state').json()['turns'], [])
        for path in ('settings', 'history', 'events', 'reports/demo'):
            self.assertNotIn(MESSAGE, self.local.get('/api/' + path).text)
        self.site.admin_auth.revoke(self.names[self.credentials['code']])
        self.denied(client)
        self.assertTrue(self.local.get('/api/settings').json()['canManageRules'])

    def test_remote_draft_needs_its_owner_and_explicit_confirmation(self):
        client = self.https_client()
        self.lan.login(client)
        self.personal_login(client)
        self.personal_login(self.local, self.enroll('样例乙'))
        self.desk.engine.rule_candidates = engine.rule_candidates
        self.desk.engine.request_rule_chat = lambda *_: dict(
            reply='模拟预览', kind='draft', changes=[dict(key='exactSpend', value=20)],
            reason=MESSAGE, acceptance='')
        self.submit.side_effect = lambda fn, *args: fn(*args)
        result = client.post(DESK + 'chat', json=dict(base=1, message=MESSAGE))
        self.assertEqual(result.status_code, 202)
        selection = dict(base=1, draft=result.json()['id'])
        self.assertEqual(self.local.post(DESK + 'preview', json=selection).status_code, 409)
        proposal = client.post(DESK + 'preview', json=selection)
        self.assertEqual(proposal.status_code, 200)
        body = dict(token=proposal.json()['token'], confirmed=True)
        self.assertEqual(self.local.post(DESK + 'confirm', json=body).status_code, 409)
        self.assertEqual(client.post(DESK + 'confirm', json=dict(body, confirmed=False)).status_code, 409)
        self.assertEqual(self.local.get('/api/settings').json()['ruleRevision'], 1)
        result = client.post(DESK + 'confirm', json=body)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['ruleRevision'], 2)
        self.assertEqual(client.post(DESK + 'confirm', json=body).status_code, 409)
        self.assertEqual(client.post(PERSONAL + 'logout', json={}).status_code, 200)
        public = client.get('/api/settings')
        self.assertEqual(public.json()['rules']['exactSpend'], 20)
        self.assertNotIn(MESSAGE, public.text)
        self.denied(client)
