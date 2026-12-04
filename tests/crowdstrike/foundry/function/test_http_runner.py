import json
from http.client import HTTPConnection
from http.server import HTTPServer
from logging import DEBUG, NOTSET, getLogger
from threading import Thread
from unittest import TestCase
from crowdstrike.foundry.function import APIError, Response
from crowdstrike.foundry.function.router import Route, Router
from crowdstrike.foundry.function.runner import new_logger
from crowdstrike.foundry.function.runner_http import HTTPRequestHandler


def echo(req):
    return Response(body={'body': req.body, 'files': {k: v.decode() for k, v in req.files.items()},
                          'context': req.context}, code=200)


def with_headers(req):
    return Response(code=201, header={'x-a': ['1', '2']})


def boom(req):
    raise RuntimeError('kaboom')


def string_code(req):
    return Response(errors=[APIError(code='404', message='missing')])


def no_code(req):
    return Response(body={'ok': True})


def errors_no_code(req):
    return Response(errors=[APIError(message='bad')])


def not_a_response(req):
    return {'ok': True}


def bad_headers(req):
    return Response(code=200, header={'x-euro': ['\u20ac'], 'x-crlf': ['a\r\nSet-Cookie: y=2'], 'x-ok': ['fine']})


SHARED = Response(code=200, body={'shared': True})


def shared(req):
    return SHARED


class TestHTTPRunner(TestCase):
    @classmethod
    def setUpClass(cls):
        router = Router({})
        for path, func in [('/echo', echo), ('/headers', with_headers), ('/boom', boom), ('/string-code', string_code),
                           ('/no-code', no_code), ('/errors-no-code', errors_no_code),
                           ('/not-a-response', not_a_response), ('/bad-headers', bad_headers),
                           ('/shared', shared)]:
            router.register(Route(method='POST', path=path, func=func))
        HTTPRequestHandler.bind_router(router)
        HTTPRequestHandler.bind_logger(getLogger('test-http-runner'))
        HTTPRequestHandler.log_message = lambda *args: None
        cls.server = HTTPServer(('127.0.0.1', 0), HTTPRequestHandler)
        Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, body, content_type='application/json'):
        if isinstance(body, dict):
            body = json.dumps(body)
        if isinstance(body, str):
            body = body.encode()
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        conn.request('POST', '/', body=body, headers={'Content-Type': content_type})
        resp = conn.getresponse()
        payload = json.loads(resp.read())
        conn.close()
        return resp, payload

    def test_json_request(self):
        resp, payload = self.post({'method': 'POST', 'url': '/echo', 'body': {'hello': 'world'}})
        self.assertEqual(200, resp.status)
        self.assertEqual({'hello': 'world'}, payload['body']['body'])

    def test_multipart_request(self):
        boundary = 'xyzboundary'
        parts = [
            ('name="meta"', json.dumps({'method': 'POST', 'url': '/echo', 'context': {'c': 1}})),
            ('name="body"', json.dumps({'hello': 'world'})),
            ('name="file"; filename="a.txt"', 'file contents'),
        ]
        body = ''.join(f'--{boundary}\r\nContent-Disposition: form-data; {d}\r\n\r\n{v}\r\n' for d, v in parts)
        body += f'--{boundary}--\r\n'
        resp, payload = self.post(body, content_type=f'multipart/form-data; boundary={boundary}')
        self.assertEqual(200, resp.status)
        self.assertEqual({'body': {'hello': 'world'}, 'files': {'a.txt': 'file contents'}, 'context': {'c': 1}},
                         payload['body'])

    def test_handler_headers_without_request_headers(self):
        resp, _ = self.post({'method': 'POST', 'url': '/headers'})
        self.assertEqual(201, resp.status)
        self.assertEqual('1;2', resp.getheader('X-A'))

    def test_handler_headers_with_request_headers(self):
        resp, _ = self.post({'method': 'POST', 'url': '/headers', 'params': {'header': {'accept': ['*/*']}}})
        self.assertEqual(201, resp.status)
        self.assertEqual('1;2', resp.getheader('X-A'))

    def test_platform_trace_headers_echoed(self):
        header = {'X-Cs-Traceid': ['abc'], 'x-cs-executionid': ['exec'], 'X-Cs-Origin': ['origin']}
        resp, _ = self.post({'method': 'POST', 'url': '/headers', 'params': {'header': header}})
        self.assertEqual(201, resp.status)
        self.assertEqual('abc', resp.getheader('X-Cs-Traceid'))
        self.assertEqual('exec', resp.getheader('X-Cs-Executionid'))
        self.assertEqual('origin', resp.getheader('X-Cs-Origin'))
        self.assertEqual('1;2', resp.getheader('X-A'))

    def test_handler_exception_returns_500(self):
        with self.assertLogs('test-http-runner', level='ERROR') as logs:
            resp, payload = self.post({'method': 'POST', 'url': '/boom'})
        self.assertEqual(500, resp.status)
        self.assertEqual([{'code': 500, 'message': 'Internal Server Error'}], payload['errors'])
        self.assertIn('RuntimeError: kaboom', logs.output[0])

    def test_malformed_json_returns_400(self):
        resp, payload = self.post('{not json')
        self.assertEqual(400, resp.status)
        self.assertEqual(400, payload['errors'][0]['code'])

    def test_mistyped_payload_returns_400(self):
        for body in [[1, 2], {'method': 'POST', 'url': '/echo', 'params': {'header': 'nope'}},
                     {'method': 'POST', 'url': '/echo', 'params': 'nope'}]:
            with self.subTest(body=body):
                resp, payload = self.post(json.dumps(body))
                self.assertEqual(400, resp.status)
                self.assertEqual(400, payload['errors'][0]['code'])

    def test_unknown_route_returns_404(self):
        resp, payload = self.post({'method': 'POST', 'url': '/nope'})
        self.assertEqual(404, resp.status)
        self.assertEqual('Not Found: POST /nope', payload['errors'][0]['message'])

    def test_string_error_code(self):
        resp, _ = self.post({'method': 'POST', 'url': '/string-code'})
        self.assertEqual(404, resp.status)

    def test_missing_code_defaults(self):
        resp, payload = self.post({'method': 'POST', 'url': '/no-code'})
        self.assertEqual(200, resp.status)
        self.assertEqual(200, payload['code'])
        resp, _ = self.post({'method': 'POST', 'url': '/errors-no-code'})
        self.assertEqual(500, resp.status)

    def test_non_response_return_value(self):
        resp, payload = self.post({'method': 'POST', 'url': '/not-a-response'})
        self.assertEqual(500, resp.status)
        self.assertIn("Got <class 'dict'> instead", payload['errors'][0]['message'])

    def test_unsafe_headers_dropped(self):
        header = {'X-Cs-Traceid': ['abc\r\nSet-Cookie: x=1'], 'X-Cs-Origin': ['\u20ac']}
        with self.assertLogs('test-http-runner', level='WARNING') as logs:
            resp, _ = self.post({'method': 'POST', 'url': '/bad-headers', 'params': {'header': header}})
        self.assertEqual(200, resp.status)
        self.assertEqual('fine', resp.getheader('X-Ok'))
        for name in ['X-Cs-Traceid', 'X-Cs-Origin', 'X-Euro', 'X-Crlf', 'Set-Cookie']:
            self.assertIsNone(resp.getheader(name), name)
        self.assertEqual(4, len(logs.output))

    def test_shared_response_not_mutated(self):
        resp, _ = self.post({'method': 'POST', 'url': '/shared', 'params': {'header': {'X-Cs-Traceid': ['abc']}}})
        self.assertEqual('abc', resp.getheader('X-Cs-Traceid'))
        resp, _ = self.post({'method': 'POST', 'url': '/shared'})
        self.assertEqual(200, resp.status)
        self.assertIsNone(resp.getheader('X-Cs-Traceid'))
        self.assertEqual({}, SHARED.header)


class TestNewLogger(TestCase):
    def test_handler_attached_once_and_level_always_debug(self):
        new_logger().setLevel(NOTSET)
        logger = new_logger()
        self.assertEqual(1, len(logger.handlers))
        self.assertEqual(DEBUG, logger.level)
