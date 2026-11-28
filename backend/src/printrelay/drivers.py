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

class TasmotaMQTTPlug:
    """Default FullTopic layout: cmnd/{topic}/POWER and stat/{topic}/POWER or RESULT.

    Each query uses a clean MQTT session, so no OFF command can be replayed after
    reconnect. Commands are never retained; the matching status is required.
    """
    def __init__(self, broker, topic: str):
        import re
        if not topic or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', topic):
            raise ValueError('Tasmota topic must be a single device name')
        self.broker = broker
        self.topic = topic
        self._state = None
        self._observed_at = 0.0

    @staticmethod
    def _parse_state(topic: str, payload: bytes) -> bool | None:
        import json
        if len(payload) > 4096: return None
        try:
            if topic.endswith('/RESULT'):
                value = json.loads(payload).get('POWER')
            else:
                value = payload.decode('ascii')
            if value == 'ON': return True
            if value == 'OFF': return False
        except (ValueError, UnicodeError, AttributeError): pass
        return None

    def _exchange(self, command: str) -> bool:
        import threading
        import paho.mqtt.client as mqtt
        from pathlib import Path
        ready = threading.Event()
        answer = threading.Event()
        result = {'error': None, 'state': None}
        cfg = self.broker
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id=f'printrelay-plug-{self.topic}', clean_session=True)
        client.username_pw_set(cfg.username, Path(cfg.password_file).read_text().strip())
        def on_connect(c, userdata, flags, reason, properties):
            if reason != 0:
                result['error'] = f'MQTT connection rejected: {reason}'
                ready.set()
                return
            c.subscribe(f'stat/{self.topic}/#', qos=1)
        def on_subscribe(c, userdata, mid, reason_codes, properties):
            if any(code.is_failure for code in reason_codes):
                result['error'] = 'MQTT status subscription denied'
                ready.set()
                return
            ready.set()
            c.publish(f'cmnd/{self.topic}/POWER', command, qos=1, retain=False)
        def on_message(c, userdata, message):
            if message.retain:
                return
            state = self._parse_state(message.topic, message.payload)
            if state is not None:
                result['state'] = state
                answer.set()
        client.on_connect = on_connect
        client.on_subscribe = on_subscribe
        client.on_message = on_message
        client.connect_async(cfg.host, cfg.port)
        client.loop_start()
        try:
            if not ready.wait(5): raise TimeoutError('MQTT connection timed out')
            if result['error']: raise RuntimeError(result['error'])
            if not answer.wait(5): raise TimeoutError('Tasmota relay state unconfirmed')
            return result['state']
        finally:
            client.disconnect()
            client.loop_stop()

    async def set_power(self, on: bool):
        import asyncio,time
        state = await asyncio.to_thread(self._exchange, 'ON' if on else 'OFF')
        if state is not on: raise RuntimeError('Tasmota relay acknowledgement mismatch')
        await asyncio.sleep(0.5)
        confirmed = await asyncio.to_thread(self._exchange, '')
        if confirmed is not on: raise RuntimeError('Tasmota relay readback mismatch')
        self._state = confirmed
        self._observed_at = time.monotonic()

    async def get_state(self):
        import asyncio,time
        if self._state is not None and time.monotonic() - self._observed_at < 10:
            return self._state
        state = await asyncio.to_thread(self._exchange, '')
        self._state = state
        self._observed_at = time.monotonic()
        return state
