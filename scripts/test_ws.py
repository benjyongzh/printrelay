"""Authenticated live-stream check through deployed Caddy TLS."""
import asyncio,base64,json,os,ssl
from pathlib import Path
import websockets

password=Path('/run/admin_password').read_text().strip()
username=os.getenv('TEST_ADMIN_USERNAME','admin')
authorization='Basic '+base64.b64encode((username+':'+password).encode()).decode()
context=ssl.create_default_context(cafile='/run/local-root.crt')
async def main():
    async with websockets.connect('wss://printrelay.home.arpa/api/v1/ws',origin='https://printrelay.home.arpa',additional_headers={'Authorization':authorization},ssl=context,proxy=None) as socket:
        data=json.loads(await asyncio.wait_for(socket.recv(),5))
        assert data['mode']=='observe'
        assert 'printers' in data and 'exhausts' in data
    print('authenticated WebSocket delivered an observe-mode snapshot')
asyncio.run(main())
async def denied():
    try:
        async with websockets.connect('wss://printrelay.home.arpa/api/v1/ws',origin='https://untrusted.example',additional_headers={'Authorization':authorization},ssl=context,proxy=None) as socket:
            await asyncio.wait_for(socket.recv(),5)
    except (websockets.exceptions.InvalidStatus,websockets.exceptions.ConnectionClosed):
        print('foreign-origin WebSocket denied')
        return
    raise AssertionError('foreign origin accepted')
asyncio.run(denied())
