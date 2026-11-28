from __future__ import annotations
import asyncio
import json
import hmac
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
import paho.mqtt.client as mqtt
import httpx
from .config import load, Config
from .domain import PrinterState, normalize
from .drivers import MockPlug, TasmotaHTTPPlug, TasmotaMQTTPlug, WLED
from .auth import COOKIE_NAME, SESSION_SECONDS, SessionAuth, TooManyAttempts

UTC = timezone.utc
CONFIG_PATH = os.getenv('PRINTRELAY_CONFIG', '/etc/printrelay/config.yaml')
ADMIN_FILE = os.getenv('PRINTRELAY_ADMIN_HASH_FILE', '/run/secrets/admin_hash')
ADMIN_USERNAME = os.getenv('PRINTRELAY_ADMIN_USERNAME', 'admin')

class Engine:
    def __init__(self):
        self.config = load(CONFIG_PATH)
        self.db = sqlite3.connect(self.config.storage.sqlite_path)
        self.db.execute('create table if not exists config_overrides (id text primary key, data text not null)')
        self.db.execute('create table if not exists config_revision (singleton integer primary key check(singleton=1), revision integer not null)')
        self.db.execute('insert or ignore into config_revision values (1,1)')
        self.config_revision = self.db.execute('select revision from config_revision where singleton=1').fetchone()[0]
        for id, data in self.db.execute('select id,data from config_overrides'):
            exhaust = next((e for e in self.config.exhausts if e.id == id), None)
            if exhaust:
                for key, value in json.loads(data).items(): setattr(exhaust, key, value)
        self.config = Config.model_validate(self.config.model_dump())
        self.states = {p.id: PrinterState() for p in self.config.printers}
        self.plugs = {
            e.id: MockPlug() if e.driver == 'mock' else
            TasmotaHTTPPlug(e.host) if e.driver == 'tasmota_http' else
            TasmotaMQTTPlug(self.config.mqtt, e.topic)
            for e in self.config.exhausts
        }
        self.leds = {i.id: WLED(i.host, i.led_count, i.brightness) for i in self.config.indicators if i.driver == 'wled'}
        self.last_led = {}
        self.desired = {e.id: True for e in self.config.exhausts}
        self.observed = {e.id: None for e in self.config.exhausts}
        self.overrides = {e.id: 'AUTO' for e in self.config.exhausts}
        self.force_off_until = {e.id: None for e in self.config.exhausts}
        self.errors = {}
        self.queue = asyncio.Queue(maxsize=1000)
        self.db.execute('create table if not exists events (id integer primary key, at text, kind text, detail text)')
        self.db.execute('create table if not exists state (id text primary key, data text)')
        self.db.execute('create table if not exists overrides (id text primary key, mode text)')
        self.db.commit()
        self.auth = SessionAuth(self.db, ADMIN_USERNAME, ADMIN_FILE)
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
        self.bambuddy_reachable = None
        self.client = None

    async def probe_bambuddy(self):
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            while True:
                try:
                    response = await client.get(os.getenv('BAMBUDDY_HEALTH_URL', 'http://bambuddy:8000/health'))
                    self.bambuddy_reachable = response.status_code == 200
                except httpx.HTTPError:
                    self.bambuddy_reachable = False
                await asyncio.sleep(15)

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
                    if self.overrides[e.id] == 'FORCE_OFF' and self.force_off_until[e.id] and now >= self.force_off_until[e.id]:
                        self.overrides[e.id] = 'AUTO'
                        self.force_off_until[e.id] = None
                        self.event('override_expired', e.id)
                    associated = [self.states[p.id] for p in self.config.printers if p.exhaust_id == e.id]
                    demand = not self.mqtt_connected or self.source_online is False or not associated or any(s.demands_on(now, e.stale_after_seconds, e.idle_confirmation_seconds) for s in associated)
                    manual_off = self.overrides[e.id] == 'FORCE_OFF' and self.force_off_until[e.id] and now < self.force_off_until[e.id]
                    desired = False if manual_off else demand or self.overrides[e.id] == 'FORCE_ON'
                    self.desired[e.id] = desired
                    if self.config.mode != 'armed': continue
                    try:
                        if not desired:
                            now2 = datetime.now(UTC)
                            manual_off = self.overrides[e.id] == 'FORCE_OFF' and self.force_off_until[e.id] and now2 < self.force_off_until[e.id]
                            if not manual_off and (not self.mqtt_connected or self.source_online is False or not self.queue.empty() or self.overrides[e.id] == 'FORCE_ON' or any(s.demands_on(now2, e.stale_after_seconds, e.idle_confirmation_seconds) for s in associated)): continue
                        observed = await self.plugs[e.id].get_state()
                        self.observed[e.id] = observed
                        if observed is not desired:
                            current = datetime.now(UTC)
                            manual_off = self.overrides[e.id] == 'FORCE_OFF' and self.force_off_until[e.id] and current < self.force_off_until[e.id]
                            if not desired and not manual_off and (not self.queue.empty() or self.overrides[e.id] == 'FORCE_ON' or any(s.demands_on(current, e.stale_after_seconds, e.idle_confirmation_seconds) for s in associated)): continue
                            if not desired and self.overrides[e.id] == 'FORCE_OFF' and not manual_off: continue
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
    source_task = asyncio.create_task(engine.probe_bambuddy())
    yield
    task.cancel()
    source_task.cancel()
    if engine.client: engine.client.loop_stop()
    engine.db.close()

app = FastAPI(title='PrintRelay', lifespan=lifespan)

def require_origin(request: Request):
    if request.headers.get('origin') != f'https://{request.headers.get("host")}':
        raise HTTPException(403, 'invalid origin')

async def auth(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not engine.auth.valid(token):
        raise HTTPException(401, 'sign in required')
    if request.method not in ('GET', 'HEAD'):
        require_origin(request)
        supplied = request.headers.get('x-csrf-token', '')
        if not hmac.compare_digest(supplied, engine.auth.csrf(token)):
            raise HTTPException(403, 'invalid session token')

class LoginRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)

@app.post('/api/v1/auth/login')
async def login(request: Request, body: LoginRequest):
    require_origin(request)
    try:
        result = engine.auth.login(body.username, body.password, request.client.host if request.client else 'unknown')
    except TooManyAttempts:
        raise HTTPException(429, 'too many attempts; try again in five minutes')
    if not result:
        raise HTTPException(401, 'incorrect username or password')
    token, expires = result
    response = JSONResponse({'username': engine.auth.username, 'csrf_token': engine.auth.csrf(token), 'expires_at': expires})
    response.set_cookie(COOKIE_NAME, token, max_age=SESSION_SECONDS, httponly=True, secure=True, samesite='strict', path='/')
    return response

@app.get('/api/v1/auth/session', dependencies=[Depends(auth)])
async def session(request: Request):
    return {'username': engine.auth.username, 'csrf_token': engine.auth.csrf(request.cookies[COOKIE_NAME])}

@app.post('/api/v1/auth/logout', dependencies=[Depends(auth)])
async def logout(request: Request):
    engine.auth.logout(request.cookies.get(COOKIE_NAME))
    response = JSONResponse({'signed_out': True})
    response.delete_cookie(COOKIE_NAME, path='/', secure=True, httponly=True, samesite='strict')
    return response

@app.get('/health/live')
def live(): return {'status':'alive'}

@app.get('/health/ready')
def ready(): return {'status':'observe' if engine.config.mode == 'observe' else 'degraded' if engine.errors or not engine.mqtt_connected else 'ready'}

@app.get('/api/v1/snapshot', dependencies=[Depends(auth)])
async def snapshot():
    now = datetime.now(UTC)
    return {'mode':engine.config.mode,'mqtt_connected':engine.mqtt_connected,'source_online':engine.source_online,
            'bambuddy_reachable':engine.bambuddy_reachable,
            'printers':{id:{'activity':s.activity,'progress':s.progress,'last_live':s.last_live,'cooldown_until':s.cooldown_until,'recovery_until':s.recovery_until,'fault':s.fault} for id,s in engine.states.items()},
            'exhausts':{id:{'desired_on':engine.desired[id],'observed_on':engine.observed[id],'override':engine.overrides[id],'override_until':engine.force_off_until[id],'error':engine.errors.get(id)} for id in engine.plugs},
            'events':[{'at':at,'kind':kind,'detail':detail} for at,kind,detail in engine.db.execute('select at,kind,detail from events order by id desc limit 50')]}

@app.websocket('/api/v1/ws')
async def stream(websocket: WebSocket):
    origin = websocket.headers.get('origin')
    host = websocket.headers.get('host')
    token = websocket.cookies.get(COOKIE_NAME)
    if origin != f'https://{host}' or not engine.auth.valid(token):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            if not engine.auth.valid(token):
                await websocket.close(code=1008)
                return
            await websocket.send_json(await snapshot())
            await asyncio.sleep(3)
    except WebSocketDisconnect:
        pass

@app.get('/api/v1/config', dependencies=[Depends(auth)])
async def get_config():
    return {'revision': engine.config_revision, 'config': engine.config.model_dump()}

class ExhaustTuning(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)
    exhaust_id: str
    cooldown_seconds: int | None = Field(None, ge=0, le=86400)
    stale_after_seconds: int | None = Field(None, ge=10, le=3600)
    idle_confirmation_seconds: int | None = Field(None, ge=0, le=3600)
    recovery_cooldown_seconds: int | None = Field(None, ge=0, le=86400)

@app.patch('/api/v1/config/exhaust', dependencies=[Depends(auth)])
async def tune_exhaust(body: ExhaustTuning):
    if engine.config.mode != 'observe': raise HTTPException(409, 'enter observe mode before changing configuration')
    if body.revision != engine.config_revision: raise HTTPException(409, 'configuration revision changed; reload and retry')
    candidate = engine.config.model_copy(deep=True)
    exhaust = next((e for e in candidate.exhausts if e.id == body.exhaust_id), None)
    if not exhaust: raise HTTPException(404, 'unknown exhaust')
    updates = body.model_dump(exclude_none=True, exclude={'revision', 'exhaust_id'})
    if not updates: raise HTTPException(422, 'no changes requested')
    for key, value in updates.items(): setattr(exhaust, key, value)
    candidate = Config.model_validate(candidate.model_dump())
    existing = engine.db.execute('select data from config_overrides where id=?', (body.exhaust_id,)).fetchone()
    merged = json.loads(existing[0]) if existing else {}
    merged.update(updates)
    engine.db.execute('insert or replace into config_overrides values (?,?)', (body.exhaust_id, json.dumps(merged)))
    engine.db.execute('update config_revision set revision=revision+1 where singleton=1')
    engine.db.commit()
    engine.config = candidate
    engine.config_revision += 1
    for printer in engine.config.printers:
        if printer.exhaust_id == body.exhaust_id:
            state = engine.states[printer.id]
            state.idle_samples = 0
            state.idle_since = None
            state.fault = 'configuration changed; awaiting fresh telemetry'
    engine.event('config_updated', f'{body.exhaust_id}: {list(updates)}')
    return {'revision': engine.config_revision, 'exhaust': exhaust.model_dump()}

@app.post('/api/v1/exhausts/{id}/force-on', dependencies=[Depends(auth)])
async def force_on(id: str):
    if id not in engine.plugs: raise HTTPException(404)
    engine.overrides[id] = 'FORCE_ON'
    engine.force_off_until[id] = None
    engine.db.execute('insert or replace into overrides values (?,?)', (id, 'FORCE_ON'))
    engine.db.commit()
    engine.event('override',f'{id}: FORCE_ON')
    return {'override':'FORCE_ON'}

@app.post('/api/v1/exhausts/{id}/auto', dependencies=[Depends(auth)])
async def auto(id: str):
    if id not in engine.plugs: raise HTTPException(404)
    engine.overrides[id] = 'AUTO'
    engine.force_off_until[id] = None
    engine.db.execute('insert or replace into overrides values (?,?)', (id, 'AUTO'))
    engine.db.commit()
    engine.event('override',f'{id}: AUTO')
    return {'override':'AUTO'}

class ForceOffRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=8, max_length=300)
    minutes: int = Field(ge=1, le=15)

@app.post('/api/v1/exhausts/{id}/force-off', dependencies=[Depends(auth)])
async def force_off(id: str, body: ForceOffRequest):
    if id not in engine.plugs: raise HTTPException(404)
    engine.overrides[id] = 'FORCE_OFF'
    engine.force_off_until[id] = datetime.now(UTC) + timedelta(minutes=body.minutes)
    engine.db.execute('insert or replace into overrides values (?,?)', (id, 'AUTO'))
    engine.db.commit()
    engine.event('maintenance_force_off', f'{id}: {body.minutes} min; reason={body.reason}')
    return {'override':'FORCE_OFF','until':engine.force_off_until[id]}

STATIC = Path('/app/static')
if STATIC.exists():
    app.mount('/assets', StaticFiles(directory=STATIC/'assets'), name='assets')
    @app.get('/')
    def index(): return FileResponse(STATIC/'index.html')
