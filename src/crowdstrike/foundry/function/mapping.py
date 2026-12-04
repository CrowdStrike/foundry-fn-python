"""Data mapping utilities for CrowdStrike Foundry Function FDK."""


from dataclasses import dataclass, fields, is_dataclass
from typing import Union
from crowdstrike.foundry.function.model import Request, RequestParams, Response


def response_to_dict(r: Response) -> dict:
    """Convert a :class:`Response` to a dictionary.

    :param r: :class:`Response` instance to convert.
    :return: Dictionary version of the provided instance.
    """
    body = r.body
    errors = []
    header = {}

    if r.errors is not None:
        for e in r.errors:
            errors.append({'code': e.code, 'message': e.message})
    if r.header is not None:
        header = r.header

    d = {'code': r.code}
    if body is not None:
        d['body'] = body
    if len(errors) > 0:
        d['errors'] = errors
    if len(header) > 0:
        d['header'] = header

    return d


def dict_to_request(d: dict) -> Request:
    """Convert a dictionary to a :class:`Request`.

    :param d: Dictionary instance to attempt to map.
    :return: :class:`Request` instance populated by the given dictionary.
    """
    _require_dict('request payload', d)
    _require_dict('params', d.get('params'))
    for k in ('header', 'query'):
        _require_dict(f'params.{k}', (d.get('params') or {}).get(k))
    req = dict_to_dataclass(d, Request())
    req.params = dict_to_dataclass(d.get('params', None), RequestParams())
    if req.params.header is not None and len(req.params.header) > 0:
        h = {}
        for k, v in req.params.header.items():
            h[canonize_header(k)] = v
        req.params.header = h
    return req


def _require_dict(name: str, v):
    if v is not None and not isinstance(v, dict):
        raise TypeError(f'{name} must be an object, got {type(v).__name__}')


def dict_to_dataclass(d: Union[dict, None], dc) -> Union[None, dataclass]:
    """Map the contents of a dictionary to a dataclass object.

    :param d: Dictionary from which to extract values.
    :param dc: Dataclass to receive the values.
    :return: Provided dataclass object.
    """
    if not is_dataclass(dc):
        raise TypeError(f'provided argument dc is of type {type(dc)} instead of dataclass')
    if d is None:
        return dc

    for f in fields(dc):
        d_key = f.name
        if len(f.metadata) > 0:
            k = f.metadata.get('key', '')
            if k != '':
                d_key = k

        d_value = d.get(d_key, None)
        if d_value is not None:
            setattr(dc, f.name, d_value)

    return dc


def canonize_header(h: str) -> str:
    """Convert a header key into its canonical version.

    :param h: Header key.
    :return: Canonized version.
    """
    canon = ''
    upper = True
    for c in h:
        if upper:
            canon += c.upper()
        else:
            canon += c.lower()

        upper = c == '-'
    return canon
