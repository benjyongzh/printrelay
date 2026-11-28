from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal
import json
import math

UTC = timezone.utc
ACTIVE = {'RUNNING': 'printing', 'PRINTING': 'printing', 'PREPARE': 'preparing', 'PREPARING': 'preparing', 'PAUSE': 'paused', 'PAUSED': 'paused'}
TERMINAL = {'FINISH': 'completed', 'COMPLETED': 'completed', 'FAILED': 'failed', 'CANCELLED': 'cancelled'}
IDLE = {'IDLE'}

@dataclass(frozen=True)
class Observation:
    printer_id: str
    activity: str
    source_time: datetime | None
    received_at: datetime
    retained: bool
    progress: float | None = None
    job_id: str | None = None
    source_connected: bool = True
    printer_connected: bool = True


def normalize(topic: str, payload: bytes, retained: bool, received_at: datetime, serials: dict[str, str]) -> Observation | None:
    if len(payload) > 262144:
        raise ValueError('payload too large')
    parts = topic.split('/')
    if len(parts) != 4 or parts[1] != 'printers' or parts[3] != 'status':
        return None
    printer_id = serials.get(parts[2])
    if not printer_id:
        raise ValueError('unknown printer serial')
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError('status must be object')
    if data.get('printer_serial') != parts[2]:
        raise ValueError('payload serial does not match topic')
    raw = data.get('state', data.get('status'))
    if not isinstance(raw, str):
        raise ValueError('missing state')
    activity = ACTIVE.get(raw.upper(), TERMINAL.get(raw.upper(), 'idle' if raw.upper() in IDLE else 'unknown'))
    temperatures = data.get('temperatures')
    if temperatures is not None and not isinstance(temperatures, dict):
        raise ValueError('invalid temperatures')
    if activity == 'idle' and isinstance(temperatures, dict):
        for name in ('bed_target', 'nozzle_target'):
            target = temperatures.get(name)
            if target is not None and (isinstance(target, bool) or not isinstance(target, (int, float)) or not math.isfinite(target)):
                raise ValueError('invalid temperature target')
            if target is not None and target > 0:
                activity = 'preparing'
    p = data.get('progress')
    if p is not None:
        if isinstance(p, bool) or not isinstance(p, (int, float)) or not math.isfinite(p):
            raise ValueError('invalid progress')
        p = min(100., max(0., float(p)))
    stamp = data.get('timestamp')
    source_time = None
    if stamp is not None:
        if not isinstance(stamp, str):
            raise ValueError('invalid timestamp')
        source_time = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if source_time.tzinfo is None:
            raise ValueError('timestamp lacks timezone')
        source_time = source_time.astimezone(UTC)
    connected = data.get('connected')
    if not isinstance(connected, bool):
        raise ValueError('missing printer connectivity')
    return Observation(printer_id, activity, source_time, received_at, retained, p, str(data['job_id']) if data.get('job_id') else None, printer_connected=connected)

@dataclass
class PrinterState:
    activity: str = 'unknown'
    last_live: datetime | None = None
    last_source: datetime | None = None
    idle_since: datetime | None = None
    idle_samples: int = 0
    cooldown_until: datetime | None = None
    recovery_until: datetime | None = None
    active_epoch: int = 0
    terminal_epoch: int = -1
    progress: float | None = None
    fault: str | None = None

    def apply(self, obs: Observation, now: datetime, cooldown: int, recovery: int, stale: int = 120) -> bool:
        if obs.retained:
            return False
        if obs.source_time:
            if obs.source_time > now + timedelta(seconds=30) or (self.last_source and obs.source_time <= self.last_source):
                self.fault = 'out of order or future telemetry'
                return False
            if now - obs.source_time > timedelta(seconds=stale):
                self.fault = 'delayed telemetry'
                return False
            self.last_source = obs.source_time
        elif self.last_live and obs.received_at <= self.last_live:
            return False
        if self.last_live and now - self.last_live > timedelta(seconds=stale):
            self.idle_samples = 0
            self.idle_since = None
        self.last_live = obs.received_at
        self.progress = obs.progress
        self.fault = None
        if not obs.printer_connected or not obs.source_connected:
            self.fault = 'printer or source disconnected'
            self.idle_samples = 0
            self.idle_since = None
            return True
        old = self.activity
        if obs.activity == 'unknown':
            self.activity = 'unknown'
            self.idle_samples = 0
            return True
        if obs.activity in ('preparing', 'printing', 'paused'):
            if old not in ('preparing', 'printing', 'paused'):
                self.active_epoch += 1
            self.activity = obs.activity
            self.idle_samples = 0
            self.idle_since = None
            self.cooldown_until = None
        elif obs.activity in ('completed', 'failed', 'cancelled'):
            if self.terminal_epoch != self.active_epoch:
                self.cooldown_until = now + timedelta(seconds=cooldown)
                self.terminal_epoch = self.active_epoch
            self.activity = obs.activity
            self.idle_samples = 0
            self.idle_since = None
        elif obs.activity == 'idle':
            if old in ('preparing', 'printing', 'paused') and self.terminal_epoch != self.active_epoch:
                self.cooldown_until = now + timedelta(seconds=cooldown)
                self.terminal_epoch = self.active_epoch
            if old != 'idle' or self.idle_since is None:
                self.idle_since = now
                self.idle_samples = 0
                if old == 'unknown' and self.recovery_until is None:
                    self.recovery_until = now + timedelta(seconds=recovery)
            self.activity = 'idle'
            self.idle_samples += 1
        return True

    def demands_on(self, now: datetime, stale: int, confirmation: int) -> bool:
        if not self.last_live or (now - self.last_live).total_seconds() > stale or self.fault:
            return True
        if self.activity != 'idle' or self.idle_samples < 2 or not self.idle_since:
            return True
        if (now - self.idle_since).total_seconds() < confirmation:
            return True
        return any(x and now < x for x in (self.cooldown_until, self.recovery_until))
