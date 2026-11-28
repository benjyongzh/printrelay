from __future__ import annotations
import asyncio
import json
import hashlib
import hmac
import os
import secrets
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import paho.mqtt.client as mqtt
from .config import load
from .domain import PrinterState, normalize
from .drivers import MockPlug, TasmotaHTTPPlug, WLED

UTC = timezone.utc
CONFIG_PATH = os.getenv('PRINTRELAY_CONFIG', '/etc/printrelay/config.yaml')
ADMIN_FILE = os.getenv('PRINTRELAY_ADMIN_HASH_FILE', '/run/secrets/admin_hash')

class Engine:
    def __init__(self):
        self.config = load(CONFIG_PATH)
        self.states = {p.id: PrinterState() for p in self.config.printers}
        self.plugs = {e.id: MockPlug() if e.driver == 'mock' else TasmotaHTTPPlug(e.host) for e in self.config.exhausts}
        self.leds = {i.id: WLED(i.host, i.led_count, i.brightness) for i in self.config.indicators if i.driver == 'wled'}
        self.last_led = {}
        self.desired = {e.id: True for e in self.config.exhausts}
        self.observed = {e.id: None for e in self.config.exhausts}
        self.overrides = {e.id: 'AUTO' for e in self.config.exhausts}
        self.errors = {}
        self.queue = asyncio.Queue(maxsize=1000)
        self.db = sqlite3.connect(self.config.storage.sqlite_path)
        self.db.execute('create table if not exists events (id integer primary key, at text, kind text, detail text)')
        self.db.execute('create table if not exists state (id text primary key, data text)')
        self.db.execute('create table if not exists overrides (id text primary key, mode text)')
        self.db.commit()
        for id, mode in self.db.execute('select id,mode from overrides'):
            if id in self.overrides and mode == 'FORCE_ON': self.overrides[id] = mode
        for id, data in self.db.execute('select id,data from state'):
            if id in self.states:
                raw = json.loads(data)
                s = self.states[id]
                s.activity = raw.get('activity', 'unknown')
                s.active_epoch = raw.get('active_epoch', 0)
                s.terminal_epoch = raw.get('terminal_epoch', -1)
                for key in ('cooldown_until', 'recovery_until'):
                    if raw.get(key): setattr(s, key, datetime.fromisoformat(raw[key]))
                s.fault = 'restart: awaiting fresh telemetry'
        self.mqtt_connected = False
        self.source_online = None
        self.client = None

    def event(self, kind, detail):
        self.db.execute('insert into events(at,kind,detail) values(?,?,?)', (datetime.now(UTC).isoformat(), kind, detail))
        self.db.execute('delete from events where id not in (select id from events order by id desc limit 1000)')
        self.db.commit()

    def persist(self, id):
        s = self.states[id]
        data = {'activity':s.activity,'active_epoch':s.active_epoch,'terminal_epoch':s.terminal_epoch,
                'cooldown_until':s.cooldown_until.isoformat() if s.cooldown_until else None,
                'recovery_until':s.recovery_until.isoformat() if s.recovery_until else None}
        self.db.execute('insert or replace into state values (?,?)', (id,json.dumps(data)))
        self.db.commit()

    async def receive(self, topic, payload, retained):
        now = datetime.now(UTC)
        try:
            if topic == f'{self.config.mqtt.topic_prefix}/status':
                status = json.loads(payload)
                if status.get('status') == 'offline': self.source_online = False
                elif status.get('status') == 'online' and not retained: self.source_online = True
                return
            serials = {p.serial:p.id for p in self.config.printers}
            obs = normalize(topic, payload, retained, now, serials)
            if obs:
                p = next(p for p in self.config.printers if p.id == obs.printer_id)
                e = next(e for e in self.config.exhausts if e.id == p.exhaust_id)
                if self.states[p.id].apply(obs, now, e.cooldown_seconds, e.recovery_cooldown_seconds, e.stale_after_seconds):
                    self.source_online = True
                    self.persist(p.id)
                    self.event('telemetry', f'{p.id}: {obs.activity}')
        except Exception as exc:
            self.event('invalid_telemetry', type(exc).__name__)
            if topic == f'{self.config.mqtt.topic_prefix}/status': self.source_online = False
            serial = topic.split('/')[2] if len(topic.split('/')) > 2 else None
            affected = [p.id for p in self.config.printers if p.serial == serial]
            for id in affected:
                self.states[id].fault = 'invalid telemetry'
                self.states[id].idle_samples = 0
                self.states[id].idle_since = None

    async def tick(self):
        while True:
            try:
                while not self.queue.empty():
                    await self.receive(*self.queue.get_nowait())
                now = datetime.now(UTC)
                for e in self.config.exhausts:
                    associated = [self.states[p.id] for p in self.config.printers if p.exhaust_id == e.id]
                    demand = not self.mqtt_connected or self.source_online is False or not associated or any(s.demands_on(now, e.stale_after_seconds, e.idle_confirmation_seconds) for s in associated)
                    desired = demand or self.overrides[e.id] == 'FORCE_ON'
                    self.desired[e.id] = desired
                    if self.config.mode != 'armed': continue
                    try:
                        if not desired:
                            now2 = datetime.now(UTC)
                            if not self.mqtt_connected or self.source_online is False or not self.queue.empty() or self.overrides[e.id] == 'FORCE_ON' or any(s.demands_on(now2, e.stale_after_seconds, e.idle_confirmation_seconds) for s in associated): continue
                        observed = await self.plugs[e.id].get_state()
                        self.observed[e.id] = observed
                        if observed is not desired:
                            if not desired and (not self.queue.empty() or self.overrides[e.id] == 'FORCE_ON' or any(s.demands_on(datetime.now(UTC), e.stale_after_seconds, e.idle_confirmation_seconds) for s in associated)): continue
                            await self.plugs[e.id].set_power(desired)
                            self.observed[e.id] = await self.plugs[e.id].get_state()
                            self.event('relay', f'{e.id}: {desired} observed={self.observed[e.id]}')
                        self.errors.pop(e.id, None)
                    except Exception as exc:
                        self.errors[e.id] = type(exc).__name__
                if self.config.mode == 'armed':
                    for id, led in self.leds.items():
                        linked = [self.states[p.id] for p in self.config.printers if p.indicator_id == id]
                        if not linked: continue
                        state = next((s for s in linked if s.activity in ('printing', 'paused', 'preparing')), linked[0])
                        if not state.last_live or (now - state.last_live).total_seconds() > 120 or state.fault:
                            visual = ('unknown', None)
                        elif state.cooldown_until and now < state.cooldown_until and state.activity == 'idle':
                            visual = ('cooling', None)
                        else:
                            visual = (state.activity, state.progress)
                        if visual != self.last_led.get(id):
                            try:
                                await led.render(*visual)
                                self.last_led[id] = visual
                                self.errors.pop(id, None)
                            except Exception as exc:
                                self.errors[id] = type(exc).__name__
            except Exception as exc:
                self.event('engine_error', type(exc).__name__)
            await asyncio.sleep(2)

    def start_mqtt(self, loop):
        cfg = self.config.mqtt
        password = Path(cfg.password_file).read_text().strip()
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.client_id, clean_session=True)
        c.username_pw_set(cfg.username, password)
        c.will_set('printrelay/status', payload='offline', qos=1, retain=True)
        def connected(client, userdata, flags, reason_code, properties):
            self.mqtt_connected = reason_code == 0
            if self.mqtt_connected:
                client.subscribe(f'{cfg.topic_prefix}/status')
                client.subscribe(f'{cfg.topic_prefix}/printers/+/status')
                client.publish('printrelay/status', 'online', qos=1, retain=True)
        def disconnected(client, userdata, flags, reason_code, properties): self.mqtt_connected = False
        def message(client, userdata, msg):
            def enqueue():
                try: self.queue.put_nowait((msg.topic, msg.payload, msg.retain))
                except asyncio.QueueFull:
                    for s in self.states.values(): s.fault = 'telemetry queue overflow'
            loop.call_soon_threadsafe(enqueue)
        c.on_connect = connected
        c.on_disconnect = disconnected
        c.on_message = message
        c.reconnect_delay_set(min_delay=1, max_delay=30)
        c.connect_async(cfg.host, cfg.port)
        c.loop_start()
        self.client = c

engine = None
@asynccontextmanager
async def lifespan(app):
    global engine
    engine = Engine()
    loop = asyncio.get_running_loop()
    try: engine.start_mqtt(loop)
    except Exception as exc: engine.event('mqtt_start_error', type(exc).__name__)
    task = asyncio.create_task(engine.tick())
    yield
    task.cancel()
    if engine.client: engine.client.loop_stop()
    engine.db.close()

app = FastAPI(title='PrintRelay', lifespan=lifespan)

def auth(request: Request):
    if request.method not in ('GET', 'HEAD'):
        origin = request.headers.get('origin')
        if origin != f'https://{request.headers.get("host")}':
            raise HTTPException(403, 'invalid origin')
    header = request.headers.get('authorization', '')
    import base64
    try:
        scheme, encoded = header.split(' ',1)
        username, password = base64.b64decode(encoded).decode().split(':',1)
        iterations, salt, expected = Path(ADMIN_FILE).read_text().strip().split('$')
        actual = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations))
        if scheme.lower() == 'basic' and secrets.compare_digest(username,'admin') and hmac.compare_digest(actual,bytes.fromhex(expected)): return
    except Exception: pass
    raise HTTPException(401, 'authentication required', headers={'WWW-Authenticate':'Basic realm="PrintRelay"'})

@app.get('/health/live')
def live(): return {'status':'alive'}

@app.get('/health/ready')
def ready(): return {'status':'observe' if engine.config.mode == 'observe' else 'degraded' if engine.errors or not engine.mqtt_connected else 'ready'}

@app.get('/api/v1/snapshot', dependencies=[Depends(auth)])
async def snapshot():
    now = datetime.now(UTC)
    return {'mode':engine.config.mode,'mqtt_connected':engine.mqtt_connected,'source_online':engine.source_online,
            'printers':{id:{'activity':s.activity,'progress':s.progress,'last_live':s.last_live,'cooldown_until':s.cooldown_until,'recovery_until':s.recovery_until,'fault':s.fault} for id,s in engine.states.items()},
            'exhausts':{id:{'desired_on':engine.desired[id],'observed_on':engine.observed[id],'override':engine.overrides[id],'error':engine.errors.get(id)} for id in engine.plugs},
            'events':[{'at':at,'kind':kind,'detail':detail} for at,kind,detail in engine.db.execute('select at,kind,detail from events order by id desc limit 50')]}

@app.post('/api/v1/exhausts/{id}/force-on', dependencies=[Depends(auth)])
async def force_on(id: str):
    if id not in engine.plugs: raise HTTPException(404)
    engine.overrides[id] = 'FORCE_ON'
    engine.db.execute('insert or replace into overrides values (?,?)', (id, 'FORCE_ON'))
    engine.db.commit()
    engine.event('override',f'{id}: FORCE_ON')
    return {'override':'FORCE_ON'}

@app.post('/api/v1/exhausts/{id}/auto', dependencies=[Depends(auth)])
async def auto(id: str):
    if id not in engine.plugs: raise HTTPException(404)
    engine.overrides[id] = 'AUTO'
    engine.db.execute('insert or replace into overrides values (?,?)', (id, 'AUTO'))
    engine.db.commit()
    engine.event('override',f'{id}: AUTO')
    return {'override':'AUTO'}

STATIC = Path('/app/static')
if STATIC.exists():
    app.mount('/assets', StaticFiles(directory=STATIC/'assets'), name='assets')
    @app.get('/')
    def index(request: Request, _: None = Depends(auth)): return FileResponse(STATIC/'index.html')
