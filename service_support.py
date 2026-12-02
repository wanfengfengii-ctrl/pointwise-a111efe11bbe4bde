import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class Problem(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def require_fields(data, required=(), optional=()):
    if not isinstance(data, dict):
        raise Problem(400, 'expected_object')
    required = set(required)
    if required - data.keys() or data.keys() - (required | set(optional)):
        raise Problem(400, 'invalid_fields')


def nonempty(value, field):
    if not isinstance(value, str) or not value.strip():
        raise Problem(400, 'invalid_' + field)
    value = value.strip()
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as exc:
        raise Problem(400, 'invalid_' + field) from exc
    return value


def points_value(value, field='points', *, allow_zero=False):
    minimum = int(not allow_zero)
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        raise Problem(400, 'invalid_' + field)
    return value


@contextmanager
def transaction(path, *, write=False):
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield db
        db.commit()
    finally:
        # Closing an uncommitted connection also rolls back failed writes.
        db.close()


def install_schema(db, statements):
    for statement in statements:
        db.execute(statement)


def request_json(base, path, body=None, *, timeout=8):
    data = None if body is None else json_text(body).encode('utf-8')
    headers = {} if data is None else {'Content-Type': 'application/json'}
    request = Request(base.rstrip('/') + path, data=data, headers=headers)
    opener = build_opener(ProxyHandler({}))
    try:
        response = opener.open(request, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        result = json.load(response)
        if not isinstance(result, dict):
            raise ValueError('HTTP response must be a JSON object')
        return response.status, result


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        self._serve('GET')

    def do_POST(self):
        self._serve('POST')

    def _body(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError as exc:
            raise Problem(400, 'invalid_length') from exc
        if not 0 < length <= 65536:
            raise Problem(400, 'invalid_length')
        try:
            body = json.loads(self.rfile.read(length).decode('utf-8'))
        except (UnicodeError, ValueError) as exc:
            raise Problem(400, 'invalid_json') from exc
        if not isinstance(body, dict):
            raise Problem(400, 'expected_object')
        return body

    def _serve(self, method):
        try:
            try:
                url = urlsplit(self.path)
                parts = tuple(unquote(part) for part in url.path.split('/')[1:])
                raw_query = parse_qs(url.query, keep_blank_values=True, max_num_fields=16)
            except ValueError as exc:
                raise Problem(400, 'invalid_url') from exc
            if any(len(values) != 1 for values in raw_query.values()):
                raise Problem(400, 'repeated_query_parameter')
            query = {key: values[0] for key, values in raw_query.items()}
            body = self._body() if method == 'POST' else None
            reply = self.dispatch(method, parts, query, body)
        except Problem as error:
            reply = error.status, {'error': error.code}
        if reply is None:
            return
        status, value = reply
        encoded = json_text(value).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            return


def http_server(handler, host, port, **app):
    server = ThreadingHTTPServer((host, port), handler)
    server.app = SimpleNamespace(**app)
    return server
