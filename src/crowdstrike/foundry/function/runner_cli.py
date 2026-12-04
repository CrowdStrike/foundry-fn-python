"""CLI runner for CrowdStrike Foundry Functions FDK."""
import argparse
import json
from typing import Union
from crowdstrike.foundry.function.context import ctx_request
from crowdstrike.foundry.function.mapping import dict_to_request
from crowdstrike.foundry.function.model import APIError, FDKException, Request, Response
from crowdstrike.foundry.function.runner import RunnerBase, new_logger, render_response


class CLIRunner(RunnerBase):
    """Runs the user's request without starting an HTTP server."""

    def __init__(self):
        """Initialize the CLI runner."""
        RunnerBase.__init__(self)
        self.logger = None
        self.headers = None
        self.data = None
        self.args = None

        self._setup_arguments()

    def _setup_arguments(self):
        self.parser = argparse.ArgumentParser(
            description=(
                "Invoke the function handler with the provided input without starting an HTTP server. "
                "If one or more arguments are provided, the function is executed without starting an HTTP server. "
                "If no arguments are provided, an HTTP server is started to listen for requests."
            )
        )

        self.parser.add_argument(
            '-d', '--data', type=str,
            help='Path to a JSON file containing the "method", "url", and optionally the "body" and "params" fields.'
        )
        self.parser.add_argument(
            '-H', '--header', type=str, action='append', nargs='*',
            help="Optional HTTP request headers to provide to the function handler"
        )
        # This is used to simulate file input when content-type is multipart/form-data, value must be a file
        self.parser.add_argument(
            '-f', '--file', type=str, action='append', nargs='*',
            help='Optional file input to the function handler.'
            'The "Content-Type: multipart/form-data" header must also be specified for file input.'
        )

    def _process_headers(self, headers: list):
        for header in headers:
            name_value = header[0].split(":")
            if len(name_value) != 2:
                self.parser.error('Invalid header. Must be in "name: value" format.')
            header_name = name_value[0].strip().lower()
            if header_name not in self.headers:
                self.headers[header_name] = name_value[1].strip().lower()

    def _add_headers(self, payload: dict):
        # add request headers provided on the command line to the input
        # payload to make them available to the function handler
        if not self.headers:
            return
        payload_params = payload.setdefault('params', {})
        payload_headers = payload_params.setdefault('header', {})
        for header_name, header_value in self.headers.items():
            payload_headers[header_name] = [header_value]

    def _verify_arguments(self):
        self.headers = {}
        if self.args.header:
            self._process_headers(self.args.header)

        if self.args.file:
            content_type = self.headers.get('content-type', 'application/json')
            if not content_type.startswith('multipart/form-data'):
                self.parser.print_help()
                self.parser.error('Also provide -H "Content-Type: multipart/form-data" to use the --file argument')

    def run(self, *args, **kwargs):
        """Execute the requested function handler with the input provided on the command line."""
        self.logger = kwargs.get('logger', None)
        if self.logger is None:
            self.logger = new_logger()

        self.args = self.parser.parse_args()
        self._verify_arguments()

        self.logger.info('Running without HTTP server')
        self._exec_request()

    def _exec_request(self):
        req = self._read_request()
        ctx_request.set(req)
        try:
            resp = self.router.route(req, logger=self.logger)
        except FDKException as fe:
            resp = Response(errors=[APIError(code=fe.code, message=fe.message)])
        self._write_response(req, resp)

    def _read_request(self) -> Request:
        payload = self._read_json_request()
        self._add_headers(payload)
        content_type = self.headers.get('content-type', 'application/json')
        if content_type.startswith('multipart/form-data'):
            payload['files'] = self._read_multipart_request()
        return dict_to_request(payload)

    def _read_json_request(self) -> dict:
        payload = {}
        with open(self.args.data, 'r') as fd:
            payload = json.load(fd)
        return payload

    def _read_multipart_request(self) -> dict:
        files = {}
        for file in self.args.file:
            with open(file[0], 'r') as fd:
                files[file[0]] = fd.read().encode('utf-8')
        return files

    def _write_response(self, req: Request, resp: Union[Response, None]):
        resp, payload = render_response(req, resp, self.logger)

        print('')
        print(f'Status code: {resp.code}')
        print(f'Response Header: Content-Length: {str(len(payload))}')
        print('Response Header: Content-Type: application/json')
        for k, v in resp.header.items():
            print(f'Response Header: {k}: {v}')
        print('Response Payload:')
        print(payload)
