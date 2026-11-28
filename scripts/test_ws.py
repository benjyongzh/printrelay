"""Authenticated session and live-stream check through deployed Caddy TLS."""
import asyncio
import json
import os
import ssl
from pathlib import Path
import httpx
import websockets

username = os.getenv('TEST_ADMIN_USERNAME', 'admin')
password = Path('/run/admin_password').read_text().strip()
ca_file = '/run/local-root.crt'
base = 'https://printrelay.home.arpa'
with httpx.Client(verify=ca_file, trust_env=False, timeout=5) as client:
    response = client.post(base + '/api/v1/auth/login', json={'username': username, 'password': password}, headers={'Origin': base})
    response.raise_for_status()
    cookie = client.cookies.get('printrelay_session')
    assert cookie

context = ssl.create_default_context(cafile=ca_file)
async def main():
    headers = {'Cookie': f'printrelay_session={cookie}'}
    async with websockets.connect('wss://printrelay.home.arpa/api/v1/ws', origin=base, additional_headers=headers, ssl=context, proxy=None) as socket:
        data = json.loads(await asyncio.wait_for(socket.recv(), 5))
        assert data['mode'] == 'observe'
        assert 'printers' in data and 'exhausts' in data
    print('authenticated WebSocket delivered an observe-mode snapshot')
    try:
        async with websockets.connect('wss://printrelay.home.arpa/api/v1/ws', origin='https://untrusted.example', additional_headers=headers, ssl=context, proxy=None) as socket:
            await asyncio.wait_for(socket.recv(), 5)
    except (websockets.exceptions.InvalidStatus, websockets.exceptions.ConnectionClosed):
        print('foreign-origin WebSocket denied')
        return
    raise AssertionError('foreign origin accepted')
asyncio.run(main())
