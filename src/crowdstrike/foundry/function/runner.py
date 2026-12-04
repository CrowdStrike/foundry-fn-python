"""Runner base classes for CrowdStrike Foundry Function FDK."""
import dataclasses
import json
import signal
import sys
from abc import ABC, abstractmethod
from http.client import INTERNAL_SERVER_ERROR, OK
from logging import Formatter, Logger, StreamHandler, getLogger
from sys import stdout
from typing import Tuple, Union
from crowdstrike.foundry.function.mapping import canonize_header, response_to_dict
from crowdstrike.foundry.function.model import APIError, Request, Response
from crowdstrike.foundry.function.router import Router

_ECHOED_HEADERS = ('X-Cs-Executionid', 'X-Cs-Origin', 'X-Cs-Traceid')


def new_logger() -> Logger:
    """Return the cs-logger at DEBUG, attaching its stdout handler on first use only."""
    logger = getLogger('cs-logger')
    logger.setLevel('DEBUG')
    if not logger.handlers:
        h = StreamHandler(stdout)
        h.setFormatter(Formatter('%(asctime)s [%(levelname)s]  %(filename)s %(funcName)s:%(lineno)d  ->  %(message)s'))
        logger.addHandler(h)
    return logger


def render_response(req: Request, resp: Union[Response, None], logger: Logger) -> Tuple[Response, str]:
    """Settle the status code and headers of a copy of a handler's response and serialize it to a JSON payload."""
    if not isinstance(resp, Response):
        msg = f'Object is not of type {Response.__name__}. Got {type(resp)} instead.'
        resp = Response(errors=[APIError(code=INTERNAL_SERVER_ERROR, message=msg)])
    # Handlers may return a shared Response, so never write per-request state into theirs.
    resp = dataclasses.replace(resp)

    if resp.code == 0:
        for e in resp.errors or []:
            try:
                e_code = int(e.code)
            except (TypeError, ValueError):
                continue
            if 100 <= e_code < 600 and resp.code < e_code:
                resp.code = e_code
        if resp.code == 0:
            resp.code = INTERNAL_SERVER_ERROR if resp.errors else OK

    resp.header = _resp_headers(req, resp, logger)
    return resp, json.dumps(response_to_dict(resp))


def _resp_headers(req: Request, resp: Response, logger: Logger) -> dict:
    headers = {canonize_header(k): v for k, v in (resp.header or {}).items() if v}
    req_header = (req.params.header if req.params is not None else None) or {}
    for key in _ECHOED_HEADERS:
        if req_header.get(key):
            headers[key] = req_header[key]
    joined = {k: ';'.join(map(str, v)) if isinstance(v, (list, tuple)) else str(v) for k, v in headers.items()}
    return {k: v for k, v in joined.items() if _header_ok(k, v, logger)}


def _header_ok(k: str, v: str, logger: Logger) -> bool:
    try:
        (k + v).encode('latin-1')
    except UnicodeEncodeError:
        logger.warning(f'dropping response header {k!r}: not latin-1 encodable')
        return False
    if '\r' in k + v or '\n' in k + v:
        logger.warning(f'dropping response header {k!r}: contains CR or LF')
        return False
    return True


class RunnerBase(ABC):
    """Abstract base class for runner implementations."""

    def __init__(self):
        """Initialize the runner."""
        self.router = None

    def bind_router(self, router: Router):
        """Set the router for the runner."""
        self.router = router

    @abstractmethod
    def run(self, *args, **kwargs):
        """Start the runtime."""
        pass


class Runner(RunnerBase):
    """Base class for runner implementations."""

    def __init__(self, runner: RunnerBase = None):
        """Initialize the runner."""
        RunnerBase.__init__(self)
        self._runner = runner

    def run(self, *args, **kwargs):
        """Start the runtime."""
        signal.signal(signal.SIGINT, shutdown)
        signal.signal(signal.SIGTERM, shutdown)

        self._runner.bind_router(self.router)
        return self._runner.run(*args, **kwargs)


def shutdown(*args):
    """Graceful shutdown."""
    print('shutting down now')
    sys.exit(0)
