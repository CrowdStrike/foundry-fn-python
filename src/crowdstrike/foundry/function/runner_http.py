"""HTTP runner for CrowdStrike Foundry Function FDK."""
import json
import os
from http.client import BAD_REQUEST, INTERNAL_SERVER_ERROR
from http.server import BaseHTTPRequestHandler, HTTPServer
from logging import Logger
import python_multipart
from typing import Union
from crowdstrike.foundry.function.context import ctx_request
from crowdstrike.foundry.function.mapping import dict_to_request
from crowdstrike.foundry.function.model import APIError, FDKException, Request, Response
from crowdstrike.foundry.function.router import Router
from crowdstrike.foundry.function.runner import RunnerBase, new_logger, render_response


def _internal_error() -> APIError:
    return APIError(code=INTERNAL_SERVER_ERROR, message='Internal Server Error')


class HTTPRunner(RunnerBase):
    """Runs the user's code as part of an HTTP server."""

    def __init__(self):
        """Initialize the HTTP runner."""
        RunnerBase.__init__(self)
        self._port = int(os.environ.get('PORT', '8081'))

    def run(self, *args, **kwargs):
        """Start the HTTP server and listen for requests."""
        logger = kwargs.get('logger', None)
        if logger is None:
            logger = new_logger()
        HTTPRequestHandler.bind_logger(logger)

        HTTPRequestHandler.bind_router(self.router)
        logger.info(f'running at port {self._port}')
        HTTPServer(('', self._port), HTTPRequestHandler).serve_forever()


class HTTPRequestHandler(BaseHTTPRequestHandler):
    """Implements the HTTP request handlers."""

    _logger = None
    _router = None

    @staticmethod
    def bind_logger(logger: Logger):
        """Set the logger to use."""
        HTTPRequestHandler._logger = logger

    @staticmethod
    def bind_router(router: Router):
        """Set the router to use."""
        HTTPRequestHandler._router = router

    def do_DELETE(self):
        """Execute on HTTP DELETE."""
        self._exec_request()

    def do_GET(self):
        """Execute on HTTP GET."""
        self._exec_request()

    def do_HEAD(self):
        """Execute on HTTP HEAD."""
        self._exec_request()

    def do_OPTIONS(self):
        """Execute on HTTP OPTIONS."""
        self._exec_request()

    def do_PATCH(self):
        """Execute on HTTP PATCH."""
        self._exec_request()

    def do_POST(self):
        """Execute on HTTP POST."""
        self._exec_request()

    def do_PUT(self):
        """Execute on HTTP PUT."""
        self._exec_request()

    def _exec_request(self):
        logger = HTTPRequestHandler._logger
        logger.info('received request')
        try:
            req = self._read_request()
        except Exception as e:
            logger.warning(f'invalid request payload: {e!r}')
            self._write_response(Request(), Response(errors=[APIError(code=BAD_REQUEST, message=f'Bad Request: {e}')]))
            return
        ctx_request.set(req)
        try:
            resp = HTTPRequestHandler._router.route(req, logger=logger)
        except FDKException as fe:
            resp = Response(errors=[APIError(code=fe.code, message=fe.message)])
        except Exception:
            logger.exception('unhandled exception in function handler')
            resp = Response(errors=[_internal_error()])
        self._write_response(req, resp)

    def _read_request(self) -> Request:
        content_type = self.headers.get('Content-Type', 'application/json')
        if not self.rfile.closed:
            if content_type.startswith('multipart/form-data'):
                payload = self._read_multipart_request()
            else:
                payload = self._read_json_request()
            return dict_to_request(payload)
        return dict_to_request({})

    def _read_json_request(self) -> dict:
        content_len = int(self.headers.get('Content-Length', 0))
        payload = self.rfile.read(content_len).decode('utf-8').strip()
        payload = json.loads(payload)
        return payload

    def _read_multipart_request(self) -> dict:
        body = {}
        files = {}
        req = {}

        def on_field(field):
            nonlocal body, req
            fname = field.field_name.decode('utf-8').strip()
            if fname == 'meta':
                value = field.value
                req = json.loads(value.decode('utf-8').strip())
            elif fname == 'body':
                value = field.value
                body = json.loads(value.decode('utf-8').strip())

        def on_file(file):
            nonlocal files  # noqa: F824
            # Offset will currently be at the end of the buffer.
            # Need to reset it to the beginning so we can read it.
            file.file_object.seek(0)
            files[file.file_name.decode('utf-8')] = file.file_object.read(-1)

        python_multipart.parse_form(self.headers, self.rfile, on_field=on_field, on_file=on_file)

        req['body'] = body
        req['files'] = files
        return req

    def _write_response(self, req: Request, resp: Union[Response, None]):
        logger = HTTPRequestHandler._logger
        try:
            resp, payload = render_response(req, resp, logger)
        except Exception:
            logger.exception('cannot serialize the function response')
            resp, payload = render_response(req, Response(errors=[_internal_error()]), logger)
        payload = payload.encode('utf-8')

        self.send_response(resp.code)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Content-Type', 'application/json')
        for k, v in resp.header.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)
