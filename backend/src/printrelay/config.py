from __future__ import annotations
from pathlib import Path
from typing import Literal
import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Printer(StrictModel):
    id: str
    name: str
    serial: str
    exhaust_id: str
    indicator_id: str | None = None

class Exhaust(StrictModel):
    id: str
    driver: Literal['mock', 'tasmota_http', 'tasmota_mqtt'] = 'mock'
    host: str | None = None
    topic: str | None = None
    cooldown_seconds: int = Field(1800, ge=0, le=86400)
    stale_after_seconds: int = Field(120, ge=10, le=3600)
    idle_confirmation_seconds: int = Field(10, ge=0, le=3600)
    recovery_cooldown_seconds: int = Field(1800, ge=0, le=86400)

    @field_validator('topic')
    @classmethod
    def valid_topic(cls, value):
        import re
        if value is not None and not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value):
            raise ValueError('Tasmota topic must be one device segment')
        return value

    @model_validator(mode='after')
    def driver_endpoint(self):
        if self.driver == 'tasmota_mqtt' and not self.topic:
            raise ValueError('Tasmota MQTT requires a confirmed topic')
        if self.driver == 'tasmota_http' and not self.host:
            raise ValueError('Tasmota HTTP requires a confirmed host')
        return self

class Indicator(StrictModel):
    id: str
    driver: Literal['mock', 'wled'] = 'mock'
    host: str | None = None
    led_count: int = Field(60, ge=1, le=4096)
    brightness: int = Field(128, ge=0, le=255)

class MQTT(StrictModel):
    host: str = 'mqtt-broker'
    port: int = 1883
    username: str = 'printrelay'
    password_file: str = '/run/secrets/mqtt_password'
    client_id: str = 'printrelay-vm-01'
    topic_prefix: str = 'bambuddy'

class Storage(StrictModel):
    sqlite_path: str = '/var/lib/printrelay/printrelay.sqlite3'

class Config(StrictModel):
    schema_version: Literal[1] = 1
    mode: Literal['observe', 'armed'] = 'observe'
    timezone: str = 'Asia/Singapore'
    mqtt: MQTT = MQTT()
    printers: list[Printer]
    exhausts: list[Exhaust]
    indicators: list[Indicator] = []
    storage: Storage = Storage()

    @model_validator(mode='after')
    def references(self):
        for collection in (self.printers, self.exhausts, self.indicators):
            ids = [x.id for x in collection]
            if len(ids) != len(set(ids)):
                raise ValueError('duplicate id')
        fans = {x.id for x in self.exhausts}
        leds = {x.id for x in self.indicators}
        for printer in self.printers:
            if printer.exhaust_id not in fans or (printer.indicator_id and printer.indicator_id not in leds):
                raise ValueError('unknown device reference')
        if self.mode == 'armed':
            if any(x.driver == 'mock' or (x.driver == 'tasmota_mqtt' and not x.topic) or (x.driver == 'tasmota_http' and not x.host) for x in self.exhausts):
                raise ValueError('armed mode requires a confirmed real exhaust driver and host')
            if any(x.serial.startswith('REPLACE_') for x in self.printers):
                raise ValueError('armed mode requires confirmed printer serials')
        return self

def load(path: str) -> Config:
    return Config.model_validate(yaml.safe_load(Path(path).read_text()))
