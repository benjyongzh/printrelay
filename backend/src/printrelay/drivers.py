import httpx

class MockPlug:
    def __init__(self): self.on = None
    async def set_power(self, on: bool): self.on = on
    async def get_state(self): return self.on

class TasmotaHTTPPlug:
    def __init__(self, host: str):
        if not host or '://' in host or '/' in host: raise ValueError('host must be plain LAN hostname or IP')
        self.url = f'http://{host}/cm'
    async def set_power(self, on: bool):
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(self.url, params={'cmnd': 'Power ON' if on else 'Power OFF'})
            r.raise_for_status()
            if str(r.json().get('POWER', '')).upper() != ('ON' if on else 'OFF'):
                raise RuntimeError('relay acknowledgement mismatch')
    async def get_state(self):
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(self.url, params={'cmnd': 'Power'})
            r.raise_for_status()
            return str(r.json().get('POWER', '')).upper() == 'ON'

class WLED:
    def __init__(self, host: str, count: int, brightness: int):
        if not host or '://' in host or '/' in host: raise ValueError('host must be plain LAN hostname or IP')
        self.base = f'http://{host}'
        self.count = count
        self.brightness = brightness
    async def render(self, activity: str, progress: float | None):
        colors = {'preparing': [0,136,255], 'printing': [0,255,136], 'paused': [255,170,0], 'completed': [0,255,0], 'failed': [255,0,0], 'cancelled': [255,0,0], 'unknown': [170,0,255]}
        color = colors.get(activity, [0,204,255])
        lit = int((progress or 0) * self.count / 100) if activity in ('printing','paused') and progress is not None else self.count
        payload = {'on': activity != 'idle', 'bri': self.brightness, 'seg': [
            {'id': 0, 'start': 0, 'stop': max(1, lit), 'on': lit > 0, 'col': [color], 'fx': 0},
            {'id': 1, 'start': min(lit, self.count - 1), 'stop': self.count, 'on': lit < self.count, 'col': [[0, 0, 0]], 'fx': 0}
        ]}
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.post(self.base + '/json/state', json=payload)
            r.raise_for_status()
