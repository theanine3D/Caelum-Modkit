"""MCP server of the Modkit: AI agents connect to the running Modkit and drive it (File > MCP Settings…).

Model Context Protocol (JSON-RPC 2.0), written against the specification revisions 2024-11-05, 2025-03-26 and
2025-06-18, with no dependency outside the standard library:

- Transport "Streamable HTTP": one endpoint, POST http://127.0.0.1:<port>/mcp. Each POST carries one JSON-RPC message
  (or a batch); a request is answered with Content-Type application/json, a notification with 202 Accepted. The server
  opens no event stream (GET is answered 405, which the specification allows).
- Transport "stdio": `modkit.py mcp` (stdio_bridge) reads newline-delimited JSON-RPC from stdin, forwards each message
  to the running Modkit's HTTP endpoint and writes the answers to stdout. Port and token come from the Modkit's
  settings file, so an agent's configuration holds no secret.
- Methods: initialize, ping, tools/list, tools/call, resources/list, resources/read, resources/templates/list,
  logging/setLevel; notifications are accepted and ignored. The tools are mcp_tools.TOOLS, the resources the guides
  of mcp_guides (also reachable through the `guide` tool, for clients without resources).

Safety:
- The server is off until the user turns it on, and listens on 127.0.0.1 only.
- Requests need "Authorization: Bearer <token>" (setting require_token, on by default; the token is made on first use
  and can be renewed in MCP Settings).
- A request with an Origin header that is not this machine is refused (DNS rebinding, as the specification asks).
- Settings allow_edits / allow_files / export_root bound what the tools may do (checked in mcp_tools.call).

Settings live in modkit_settings.json (beside the interface language) under "mcp".
"""
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import VERSION

PROTOCOLS = ('2025-06-18', '2025-03-26', '2024-11-05')
DEFAULT_PORT = 37650
ENDPOINT = '/mcp'
MAX_BODY = 8 << 20
DEFAULTS = {'enabled': False, 'port': DEFAULT_PORT, 'token': '', 'require_token': True, 'allow_edits': True,
            'allow_files': True, 'export_root': ''}
INSTRUCTIONS = (
    'Caelum Modkit: a mod editor for Caelum, the PC version of Phantasy Star Online Episode III: C.A.R.D. Revolution. '
    'You act on the Modkit the user has open: its disc (read-only) and its project (the mod being made). '
    'Start with modkit_status, then read guide("overview"); read guide("quests") before any story chapter or quest '
    'work, guide("cards") before any card work and guide("models") before bringing models, scenes, animations or '
    'textures into the project: they hold the rules the game imposes. Every edit is one Undo step '
    'in the project (project_undo); nothing is written to disk until project_save, and the disc image is never changed.')


# ---- settings ----

def settings_path():
    """modkit_settings.json, the file i18n keeps the interface language in (found without importing the window)."""
    override = os.environ.get('CAELUM_MODKIT_SETTINGS')   # tests: a settings file of their own
    if override:
        return Path(override)
    from .index_cache import default_directory
    return default_directory().parent / 'modkit_settings.json'


def load_settings():
    """The saved MCP settings over DEFAULTS (a token is made, and saved, the first time)."""
    try:
        data = json.loads(settings_path().read_text(encoding='utf-8'))
        saved = data.get('mcp') if isinstance(data, dict) else None
    except (OSError, ValueError):
        saved = None
    settings = dict(DEFAULTS)
    if isinstance(saved, dict):
        for key, default in DEFAULTS.items():
            if type(saved.get(key)) is type(default):
                settings[key] = saved[key]
    if not 1024 <= settings['port'] <= 65535:
        settings['port'] = DEFAULT_PORT
    if not settings['token']:
        settings['token'] = new_token()
        try:
            save_settings(settings)
        except OSError:
            pass
    return settings


def save_settings(settings):
    clean = {key: settings[key] for key in DEFAULTS}
    if type(clean['port']) is not int or not 1024 <= clean['port'] <= 65535:
        raise ValueError('The port is a number from 1024 to 65535')
    path = settings_path()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):data = {}
    except (OSError, ValueError):
        data = {}
    data['mcp'] = clean
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def new_token():
    return secrets.token_urlsafe(24)


def url(settings):
    return f'http://127.0.0.1:{settings["port"]}{ENDPOINT}'


# ---- JSON-RPC ----

class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _error(ident, code, message):
    return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}}


class Dispatcher:
    """One JSON-RPC message in, its answer (or None for a notification) out. `host` is an mcp_tools host;
    `settings` a callable returning the current settings (they may change while the server runs)."""
    def __init__(self, host, settings):
        self.host, self.settings = host, settings
        self.requests = 0
        self.last = ''

    def handle(self, message):
        if isinstance(message, list):   # a batch (revisions before 2025-06-18)
            if not message:return _error(None, -32600, 'Empty batch')
            answers = [a for a in (self.handle_one(m) for m in message) if a is not None]
            return answers or None
        return self.handle_one(message)

    def handle_one(self, message):
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            return _error(None, -32600, 'Not a JSON-RPC 2.0 message')
        if 'method' not in message:
            return None   # a response to a request of ours: the server sends none
        ident, method = message.get('id'), message['method']
        params = message.get('params') or {}
        if 'id' not in message:
            return None   # a notification (notifications/initialized, notifications/cancelled, ...)
        if not isinstance(method, str) or not isinstance(params, dict):
            return _error(ident, -32600, 'Invalid request')
        try:
            return {'jsonrpc': '2.0', 'id': ident, 'result': self.call(method, params)}
        except RpcError as error:
            return _error(ident, error.code, str(error))
        except Exception as error:   # a fault of the server itself
            return _error(ident, -32603, f'{type(error).__name__}: {error}')

    def call(self, method, params):
        from . import mcp_guides, mcp_tools
        if method == 'initialize':
            asked = params.get('protocolVersion')
            return {'protocolVersion': asked if asked in PROTOCOLS else PROTOCOLS[0],
                    'capabilities': {'tools': {'listChanged': False}, 'resources': {'subscribe': False, 'listChanged': False},
                                     'logging': {}},
                    'serverInfo': {'name': 'caelum-modkit', 'title': 'Caelum Modkit', 'version': VERSION},
                    'instructions': INSTRUCTIONS}
        if method == 'ping':
            return {}
        if method == 'logging/setLevel':
            return {}
        if method == 'tools/list':
            return {'tools': mcp_tools.listing()}
        if method == 'tools/call':
            name, arguments = params.get('name'), params.get('arguments') or {}
            if name not in mcp_tools.TOOLS:
                raise RpcError(-32602, f'Unknown tool: {name}')
            if not isinstance(arguments, dict):
                raise RpcError(-32602, 'Tool arguments must be an object')
            self.requests += 1
            self.last = f'{name} ({time.strftime("%H:%M:%S")})'
            return mcp_tools.call(self.host, self.settings(), name, arguments)
        if method == 'resources/list':
            return {'resources': [{'uri': mcp_guides.URI + topic, 'name': topic, 'title': title, 'description': title,
                                   'mimeType': 'text/markdown'} for topic, (title, _) in mcp_guides.GUIDES.items()]}
        if method == 'resources/templates/list':
            return {'resourceTemplates': []}
        if method == 'resources/read':
            uri = params.get('uri', '')
            topic = uri[len(mcp_guides.URI):] if isinstance(uri, str) and uri.startswith(mcp_guides.URI) else None
            if topic not in mcp_guides.GUIDES:
                raise RpcError(-32002, f'Resource not found: {uri}')
            return {'contents': [{'uri': uri, 'mimeType': 'text/markdown', 'text': mcp_guides.text(topic)}]}
        raise RpcError(-32601, f'Method not found: {method}')


# ---- HTTP transport ----

LOCAL_ORIGINS = ('http://127.0.0.1', 'http://localhost', 'https://127.0.0.1', 'https://localhost', 'http://[::1]', 'https://[::1]')


def origin_allowed(origin):
    """No Origin header (not a browser), or this machine (any port)."""
    if not origin or origin == 'null':
        return not origin
    return any(origin == base or origin.startswith(base + ':') for base in LOCAL_ORIGINS)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'CaelumModkitMCP/' + VERSION

    def log_message(self, *args):   # quiet: the Modkit has no console
        pass

    def _send(self, status, body=None, headers=()):
        raw = b'' if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        if body is not None:self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        for key, value in headers:self.send_header(key, value)
        self.end_headers()
        if raw:self.wfile.write(raw)

    def _refused(self):
        """Answer and return True when the request may not be served."""
        owner = self.server.owner
        if self.path.split('?', 1)[0].rstrip('/') != ENDPOINT:
            self._send(404, {'error': f'The MCP endpoint is {ENDPOINT}'});return True
        if not origin_allowed(self.headers.get('Origin')):
            self._send(403, {'error': 'Requests from this origin are not accepted'});return True
        settings = owner.settings()
        if settings['require_token']:
            given = self.headers.get('Authorization', '')
            token = given[7:].strip() if given[:7].lower() == 'bearer ' else ''
            if not token or not secrets.compare_digest(token.encode('utf-8'), settings['token'].encode('utf-8')):
                self._send(401, {'error': 'Missing or wrong access token (Authorization: Bearer <token>; see File > MCP Settings in the Modkit)'},
                           [('WWW-Authenticate', 'Bearer')])
                return True
        return False

    def do_POST(self):
        # The body is read before any refusal: an answer sent over an unread body resets the connection on Windows.
        try:
            length = int(self.headers.get('Content-Length', ''))
        except ValueError:
            self.close_connection = True
            self._send(411, {'error': 'Content-Length required'});return
        if not 0 < length <= MAX_BODY:
            self.close_connection = True
            self._send(413, {'error': 'Request body too large'});return
        body = self.rfile.read(length)
        if self._refused():return
        try:
            message = json.loads(body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            self._send(400, _error(None, -32700, 'Parse error'));return
        answer = self.server.owner.dispatcher.handle(message)
        if answer is None:self._send(202)
        else:self._send(200, answer)

    def do_GET(self):
        if self._refused():return
        self._send(405, {'error': 'This server answers POST requests only (no event stream)'}, [('Allow', 'POST')])

    def do_DELETE(self):
        if self._refused():return
        self._send(405, {'error': 'This server keeps no sessions'}, [('Allow', 'POST')])


class _HttpServer(ThreadingHTTPServer):
    """One program per port. On Windows SO_REUSEADDR (http.server's default) lets a second program bind a port that
    is in use, so two Modkits would share one: take the port exclusively there."""
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'

    def server_bind(self):
        import socket
        if os.name == 'nt' and hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Server:
    """The HTTP server on its own threads. start() / stop(); `error` holds why it is not running."""
    def __init__(self, host, settings=None):
        self._settings = dict(settings or load_settings())
        self.dispatcher = Dispatcher(host, self.settings)
        self.httpd = None
        self.thread = None
        self.error = ''
        self.lock = threading.Lock()

    def settings(self):
        with self.lock:
            return dict(self._settings)

    def update(self, settings):
        """New settings; the server restarts when it runs and the port changed."""
        with self.lock:
            moved = settings['port'] != self._settings['port']
            self._settings = dict(settings)
        if self.running and moved:
            self.stop();self.start()

    def apply(self, settings):
        """Save the settings and bring the server to them: running when "enabled", stopped otherwise. True when the
        server is in the wanted state (False: the port could not be opened, see `error`)."""
        save_settings(settings)
        self.update(settings)
        if settings['enabled']:
            return self.start()
        self.stop()
        self.error = ''
        return True

    @property
    def running(self):
        return self.httpd is not None

    def start(self):
        if self.running:return True
        port = self.settings()['port']
        try:
            httpd = _HttpServer(('127.0.0.1', port), _Handler)
        except OSError as error:
            self.error = f'Port {port} could not be opened ({error.strerror or error}). Another program may use it: choose another port.'
            return False
        httpd.owner = self
        self.httpd, self.error = httpd, ''
        self.thread = threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': 0.2}, daemon=True, name='caelum-mcp')
        self.thread.start()
        return True

    def stop(self):
        httpd, self.httpd = self.httpd, None
        if httpd is not None:
            httpd.shutdown();httpd.server_close()
        if self.thread is not None:
            self.thread.join(timeout=3);self.thread = None

    def describe(self):
        if self.running:return f'Running at {url(self.settings())}'
        return self.error or 'Stopped'


# ---- stdio transport (modkit.py mcp) ----

def post(settings, message, timeout=600):
    """One JSON-RPC message to the running Modkit; its answer (None for a notification)."""
    import urllib.request
    request = urllib.request.Request(url(settings), data=json.dumps(message).encode('utf-8'), method='POST',
                                     headers={'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                                              'Authorization': 'Bearer ' + settings['token']})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never through a proxy: this machine only
    with opener.open(request, timeout=timeout) as response:
        raw = response.read()
    return json.loads(raw.decode('utf-8')) if raw else None


NOT_RUNNING = ('Caelum Modkit is not running, or its MCP server is off. Start the Modkit, open File > MCP Settings… and '
               'turn the server on; then try again.')


def stdio_bridge(stdin=None, stdout=None):
    """Forward newline-delimited JSON-RPC between stdin/stdout and the running Modkit. Settings are read again for
    each message, so the Modkit may be started (or its port changed) while the agent is connected."""
    import urllib.error
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    for line in iter(stdin.readline, b''):
        line = line.strip()
        if not line:continue
        try:
            message = json.loads(line.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            answer = _error(None, -32700, 'Parse error')
        else:
            try:
                answer = post(load_settings(), message)
            except urllib.error.HTTPError as error:
                detail = 'the access token was refused' if error.code == 401 else f'HTTP {error.code}'
                answer = _bridge_error(message, f'The Modkit refused the request ({detail}).')
            except (OSError, ValueError):
                answer = _bridge_error(message, NOT_RUNNING)
        if answer is not None:
            stdout.write(json.dumps(answer, ensure_ascii=False).encode('utf-8') + b'\n')
            stdout.flush()
    return 0


def _bridge_error(message, text):
    """Without the Modkit: answer initialize and the listings (so the agent keeps the connection and can retry once
    the Modkit runs) and report the reason on every tool call."""
    def one(m):
        if not isinstance(m, dict) or 'id' not in m or 'method' not in m:return None
        method = m['method']
        if method == 'initialize':
            asked = (m.get('params') or {}).get('protocolVersion')
            result = {'protocolVersion': asked if asked in PROTOCOLS else PROTOCOLS[0],
                      'capabilities': {'tools': {'listChanged': False}, 'resources': {'subscribe': False, 'listChanged': False}},
                      'serverInfo': {'name': 'caelum-modkit', 'title': 'Caelum Modkit', 'version': VERSION},
                      'instructions': INSTRUCTIONS}
        elif method == 'ping':
            result = {}
        elif method == 'tools/list':
            from . import mcp_tools
            result = {'tools': mcp_tools.listing()}
        elif method == 'tools/call':
            result = {'content': [{'type': 'text', 'text': text}], 'isError': True}
        else:
            return _error(m['id'], -32000, text)
        return {'jsonrpc': '2.0', 'id': m['id'], 'result': result}
    if isinstance(message, list):
        answers = [a for a in map(one, message) if a is not None]
        return answers or None
    return one(message)


def client_commands(settings):
    """What the Help window shows: the endpoint, and the stdio command of this installation."""
    python = Path(sys.executable)
    if python.name.lower() == 'pythonw.exe' and python.with_name('python.exe').is_file():
        python = python.with_name('python.exe')   # the bridge talks over stdin/stdout
    entry = Path(__file__).resolve().parent.parent / 'modkit.py'
    return {'url': url(settings), 'token': settings['token'], 'python': str(python), 'entry': str(entry)}
