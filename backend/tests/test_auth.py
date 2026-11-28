import hashlib
import importlib
import os
import sqlite3
from pathlib import Path
import yaml
from fastapi.testclient import TestClient
from printrelay.auth import COOKIE_NAME, SessionAuth


def password_hash(password: str) -> str:
    salt = bytes.fromhex('00112233445566778899aabbccddeeff')
    return f'1000${salt.hex()}${hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 1000).hex()}\n'


def test_session_expiry_and_logout(tmp_path):
    clock = [1000.0]
    secret = tmp_path / 'hash'
    secret.write_text(password_hash('sample-password'))
    db = sqlite3.connect(':memory:')
    auth = SessionAuth(db, 'operator', str(secret), clock=lambda: clock[0])
    assert auth.login('operator', 'wrong', 'local') is None
    token, expiry = auth.login('operator', 'sample-password', 'local')
    assert auth.valid(token)
    assert not auth.valid('wrong-token')
    auth.logout(token)
    assert not auth.valid(token)
    token, expiry = auth.login('operator', 'sample-password', 'local')
    clock[0] = expiry + 1
    assert not auth.valid(token)


def test_login_csrf_and_stream(tmp_path, monkeypatch):
    app_module = importlib.import_module('printrelay.app')
    config = yaml.safe_load((Path(__file__).parents[2] / 'config/example.yaml').read_text())
    config['storage']['sqlite_path'] = str(tmp_path / 'state.sqlite3')
    config['mqtt']['password_file'] = str(tmp_path / 'mqtt-password')
    (tmp_path / 'mqtt-password').write_text('synthetic-only')
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(yaml.safe_dump(config))
    hash_path = tmp_path / 'admin_hash'
    hash_path.write_text(password_hash('sample-password'))
    monkeypatch.setattr(app_module, 'CONFIG_PATH', str(config_path))
    monkeypatch.setattr(app_module, 'ADMIN_FILE', str(hash_path))
    monkeypatch.setattr(app_module, 'ADMIN_USERNAME', 'operator')
    monkeypatch.setattr(app_module.Engine, 'start_mqtt', lambda self, loop: None)
    with TestClient(app_module.app, base_url='https://testserver') as client:
        assert client.get('/api/v1/snapshot').status_code == 401
        headers = {'Origin': 'https://testserver'}
        assert client.post('/api/v1/auth/login', json={'username': 'operator', 'password': 'wrong'}, headers=headers).status_code == 401
        response = client.post('/api/v1/auth/login', json={'username': 'operator', 'password': 'sample-password'}, headers=headers)
        assert response.status_code == 200
        csrf = response.json()['csrf_token']
        assert client.get('/api/v1/snapshot').status_code == 200
        assert client.post('/api/v1/exhausts/exhaust_main/force-on', headers=headers).status_code == 403
        assert client.post('/api/v1/exhausts/exhaust_main/force-on', headers={**headers, 'X-CSRF-Token': csrf}).status_code == 200
        with client.websocket_connect('/api/v1/ws', headers={'Origin': 'https://testserver', 'Cookie': f'{COOKIE_NAME}={client.cookies.get(COOKIE_NAME)}'}) as socket:
            assert socket.receive_json()['mode'] == 'observe'
        assert client.post('/api/v1/auth/logout', headers={**headers, 'X-CSRF-Token': csrf}).status_code == 200
        assert client.get('/api/v1/snapshot').status_code == 401
