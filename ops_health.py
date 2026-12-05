"""Check an expected demo deployment without credentials or writes."""
import argparse
import http.client
import json
from urllib.parse import urlsplit

MAX_RESPONSE = 1024


def check(origin):
    try:
        url = urlsplit(origin)
        if (not url.hostname or url.username is not None or url.password is not None
                or url.path not in ('', '/') or url.query or url.fragment
                or (url.scheme != 'https' and not (
                    url.scheme == 'http' and url.hostname in ('127.0.0.1', '::1')))):
            return 'invalid_origin'
        connection_type = (http.client.HTTPSConnection if url.scheme == 'https'
                           else http.client.HTTPConnection)
        connection = connection_type(url.hostname, url.port, timeout=3)
    except ValueError:
        return 'invalid_origin'

    def get(path):
        # No redirect handling or request credentials, including proxy credentials.
        connection.request('GET', path, headers={'Cache-Control': 'no-cache'})
        with connection.getresponse() as response:
            if (response.getheader('Set-Cookie') is not None
                    or response.headers.get_content_type() != 'application/json'
                    or response.getheader('Cache-Control') != 'no-store'):
                return response.status, None
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                return response.status, None
            try:
                return response.status, json.loads(body)
            except (ValueError, UnicodeError):
                return response.status, None

    try:
        try:
            status, config = get('/api/config')
        except (OSError, http.client.HTTPException):
            return 'http_unavailable'
        if status != 200 or not isinstance(config, dict):
            return 'unexpected_config_response'
        if config.get('demoOnly') is not True or config.get('emailRecovery') is not False:
            return 'unexpected_gate'

        # This GET reaches the ordinary session query before rejecting the
        # anonymous request. Unlike /api/state it needs no write transaction.
        try:
            status, body = get('/api/contacts')
        except (OSError, http.client.HTTPException):
            return 'protected_path_unavailable'
        if status >= 500:
            return 'protected_path_error'
        if status != 401 or body != {'error': 'Ingresá a tu cuenta para continuar.'}:
            return 'unexpected_auth_response'
        return 'healthy'
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('origin')
    args = parser.parse_args()
    result = check(args.origin)
    print(f'nagora_health {result}')
    return 0 if result == 'healthy' else 1


if __name__ == '__main__':
    raise SystemExit(main())
