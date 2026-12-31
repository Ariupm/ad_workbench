"""One local service, with optional code-protected access on a pinned office IPv4 address."""
import ipaddress
import json
import os
import secrets
import socket
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path

from fastapi.responses import FileResponse, JSONResponse

from starlette.concurrency import run_in_threadpool

from lan_code import LanCodeStore, new_code, normalize_code

COOKIE = 'term_lan_session'
LIFETIME = 8 * 3600


def fail(code, reason):
    return JSONResponse({'detail': reason}, status_code=code)


class AnalysisPolicy:
    """Local operator's choice, independent of invitation codes and sessions."""

    def __init__(self, state):
        self.path = Path(state) / 'lan-policy.json'

    def load(self):
        try:
            saved = json.loads(self.path.read_text('utf-8-sig'))
        except FileNotFoundError:
            return False
        except (OSError, ValueError, RecursionError):
            print('无法读取 data/lan-policy.json，远程分析已关闭。请在本机局域网面板重新设置。', flush=True)
            return False
        return isinstance(saved, dict) and saved.get('allowAnalysis') is True

    def save(self, enabled):
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            stage = Path(f.name)
        try:
            with stage.open('w', encoding='utf-8') as f:
                json.dump({'allowAnalysis': enabled}, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(stage, self.path)
        finally:
            stage.unlink(missing_ok=True)


class LanGateway:
    def __init__(self, port):
        self.port = port
        self.tls = False
        self.interface = None
        self.allow_analysis = False
        self.failures = {}
        self.sessions = {}
        self.code = None
        self.store = None
        self.policy = None

    def configure(self, address, *, store=None, policy=None):
        iface = ipaddress.IPv4Interface(address)
        private = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')
        if (not any(iface.network.subnet_of(ipaddress.ip_network(s)) for s in private)
                or not 24 <= iface.network.prefixlen <= 30
                or iface.ip in (iface.network.network_address, iface.network.broadcast_address)):
            raise ValueError('局域网地址或网段无效')
        code = store.load() if store is not None else None
        if code is None:
            code = new_code()
            if store is not None:
                store.save(code)
        self.interface = iface
        self.store = store
        self.policy = policy
        self.allow_analysis = policy.load() if policy is not None else False
        self._activate(code)

    def _activate(self, code):
        self.code = code
        self.sessions.clear()
        self.failures.clear()

    def rotate(self):
        value = new_code()
        while value == self.code:
            value = new_code()
        if self.store is not None:
            self.store.save(value)
        self._activate(value)

    @property
    def url(self):
        scheme = 'https' if self.tls else 'http'
        return f'{scheme}://{self.interface.ip}:{self.port}/' if self.interface else None

    def classify(self, request):
        # Uvicorn proxy headers are disabled. Trust only the socket addresses.
        if not request.client or len(request.headers.getlist('host')) != 1:
            return None
        peer = request.client.host
        host = request.headers['host'].lower()
        local = {f'127.0.0.1:{self.port}', f'localhost:{self.port}'}
        if peer == 'testclient' and host in local | {'testserver'}:
            return 'local'
        if peer == '127.0.0.1' and host in local:
            return 'local'
        if (not self.interface or host != f'{self.interface.ip}:{self.port}'
                or request.url.scheme != ('https' if self.tls else 'http')):
            return None
        try:
            ip = ipaddress.IPv4Address(peer)
        except ValueError:
            return None
        net = self.interface.network
        if ip in net and ip not in (net.network_address, net.broadcast_address):
            return 'lan'
        return None

    def session(self, request, auth=None):
        key = request.cookies.get(COOKIE)
        row = self.sessions.get(key)
        if row and row[0] == request.client.host and row[1] > time.monotonic():
            # A session opened with only an admin code must end on its revocation.
            request.state.console_key = row[2]
            if row[3] and not (auth and auth.user(request)):
                return None
            return row[2]
        return None

    async def login(self, request, auth=None):
        ip, now = request.client.host, time.monotonic()
        invalid = [at for at in self.failures.get(ip, []) if now-at < 60]
        if len(invalid) >= 6:
            return fail(429, '尝试次数较多，请一分钟后再试。')
        try:
            value = (await request.json()).get('code', '')
            clean = normalize_code(value)
        except (ValueError, AttributeError):
            return fail(400, '请输入访问码。')
        self.sessions = {k:v for k,v in self.sessions.items() if v[1] > now}
        if len(self.sessions) >= 256:
            return fail(429, '当前登录设备较多，请稍后再试。')
        token = secrets.token_urlsafe(32)
        ordinary = bool(clean) and secrets.compare_digest(clean, normalize_code(self.code))
        if ordinary:
            response = auth.logout(request) if auth and auth.cookie in request.cookies else JSONResponse({'ok': True})
        elif self.tls and auth and len(clean) == 20:
            request.state.console_key = token
            response = await run_in_threadpool(auth.login, request, clean)
        else:
            response = fail(401, '访问码不正确或已更换。')
        if response.status_code != 200:
            self.failures[ip] = invalid + [now]
            return response
        self.failures.pop(ip, None)
        previous = request.cookies.get(COOKIE)
        if previous in self.sessions and self.sessions[previous][0] == ip:
            del self.sessions[previous]
        sid = secrets.token_urlsafe(32)
        self.sessions[sid] = (ip, now + LIFETIME, token, not ordinary)
        response.set_cookie(COOKIE, sid, max_age=LIFETIME, httponly=True, samesite='strict', secure=self.tls)
        return response

    async def route(self, request, call_next, root, local_key, *, auth=None):
        scope = self.classify(request)
        if not scope:
            return fail(403, '访问地址或来源不在允许范围。')
        remote = scope == 'lan'
        request.state.remote = remote
        host = request.headers['host']
        path, method = request.url.path, request.method
        if request.headers.get('origin') not in (None, request.url.scheme + '://' + host):
            return fail(403, '请从本站打开页面。')
        if method not in ('GET','HEAD'):
            length = request.headers.get('content-length', '')
            if (method != 'POST' or not length.isdecimal() or len(length)>5 or int(length)>8192
                    or 'transfer-encoding' in request.headers
                    or request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json'):
                return fail(403, '请求格式不正确。')
        if remote and path == '/api/lan/login' and method == 'POST':
            return await self.login(request, auth)
        token = self.session(request, auth) if remote else local_key
        if remote and not token:
            if method == 'GET' and path == '/':
                return FileResponse(root/'static/lan-login.html')
            if method == 'GET' and path in ('/static/lan-login.js','/static/app.css','/static/icon.svg'):
                return await call_next(request)
            return fail(401, '请先输入局域网访问码。')
        request.state.console_key = token
        personal = path in ('/api/personal/login', '/api/personal/logout')
        managing = path.startswith('/api/rule-admin/')
        if remote and (personal or managing) and not self.tls:
            return fail(403, '切换身份和管理规则仅允许使用 HTTPS。')
        if method == 'POST':
            provided = request.headers.get('x-console-key','')
            if not provided.isascii() or not secrets.compare_digest(provided,token):
                return fail(403, '请求无效或页面已过期，请刷新页面。')
            if remote:
                if path == '/api/lan/logout':
                    self.sessions.pop(request.cookies.get(COOKIE), None)
                    result = auth.logout(request) if auth else JSONResponse({'ok': True})
                    result.delete_cookie(COOKIE, secure=self.tls)
                    return result
                if path == '/api/analyze':
                    if not self.allow_analysis and not (auth and auth.user(request)):
                        return fail(403, '请先在本机的「局域网」面板开启远程分析。')
                elif managing:
                    if not auth or not auth.user(request):
                        return fail(403, '需要管理员权限。')
                elif not personal and path != '/api/negatives/preview':
                    return fail(403, '此操作仅限本机。')
            elif self.interface and path == '/api/lan/access':
                try:
                    command = (await request.json()).get('action')
                except (ValueError, AttributeError):
                    return fail(400, '请重新打开局域网设置。')
                if command == 'rotate':
                    try:
                        self.rotate()
                    except (OSError, ValueError):
                        return fail(503, '保存新访问码失败。原码仍可使用，请检查本机存储权限。')
                elif command in ('enable','disable'):
                    enabled = command == 'enable'
                    if self.policy is not None:
                        try:
                            self.policy.save(enabled)
                        except OSError:
                            return fail(503, '保存远程分析权限失败，原设置未变。请检查本机存储权限。')
                    self.allow_analysis = enabled
                elif command != 'view':
                    return fail(400, '未识别的操作。')
                return JSONResponse(dict(url=self.url, code=self.code, allowAnalysis=self.allow_analysis))
        return await call_next(request)

    def serve(self, app, state, *, allow_lan=False):
        import uvicorn
        with ExitStack() as stack:
            def listener(ip):
                sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
                if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                sock.bind((ip,self.port))
                return sock
            listeners = [listener('127.0.0.1')]
            config = state/'lan.json'
            if allow_lan and config.is_file():
                try:
                    settings = json.loads(config.read_text('utf-8-sig'))
                    address = settings['address']
                    self.tls = settings.get('https', False)
                    if type(self.tls) is not bool:
                        raise ValueError('invalid HTTPS setting')
                    self.configure(address, store=LanCodeStore(state), policy=AnalysisPolicy(state))
                    lan_socket = listener(str(self.interface.ip))
                    if self.tls:
                        # Keep the launcher and loopback health check on HTTP. Do not
                        # downgrade the LAN socket if the certificate cannot load.
                        secure = uvicorn.Config(app, proxy_headers=False, access_log=False,
                            log_level='warning', lifespan='off', ssl_certfile=str(state/'lan.crt'),
                            ssl_keyfile=str(state/'lan.key'), ssl_keyfile_password='')
                        secure.load()
                        server = uvicorn.Server(secure)
                        worker = threading.Thread(target=server.run, kwargs={'sockets':[lan_socket]},
                                                  name='lan-https', daemon=True)
                        worker.start()
                        stack.callback(worker.join, 5)
                        stack.callback(setattr, server, 'should_exit', True)
                    else:
                        listeners.append(lan_socket)
                except (OSError,ValueError,KeyError,TypeError):
                    self.interface = None
                    print('局域网未启动。请核对网卡、HTTPS 证书与局域网访问设置。',flush=True)
            config = uvicorn.Config(app, proxy_headers=False, access_log=False, log_level='warning')
            uvicorn.Server(config).run(sockets=listeners)
