"""Isolated broker and fake Tasmota contract test. No production device or broker."""
import asyncio
import json
import os
import tempfile
import threading
from types import SimpleNamespace
import paho.mqtt.client as mqtt
from printrelay.drivers import TasmotaMQTTPlug

host=os.environ.get('TEST_MQTT_HOST','printrelay-test-broker')
device='synthetic-exhaust'
received=[]
ready=threading.Event()
relay={'on':False}
client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='synthetic-tasmota',clean_session=True)
def on_connect(c,u,f,reason,properties):
    assert reason==0
    c.subscribe(f'cmnd/{device}/POWER')
def on_subscribe(c,u,mid,reasons,properties): ready.set()
def on_message(c,u,msg):
    assert not msg.retain
    command=msg.payload.decode('ascii')
    received.append(command)
    if command=='ON':relay['on']=True
    elif command=='OFF':relay['on']=False
    elif command!='':raise AssertionError(command)
    c.publish(f'stat/{device}/RESULT',json.dumps({'POWER':'ON' if relay['on'] else 'OFF'}),qos=1,retain=False)
client.on_connect=on_connect
client.on_subscribe=on_subscribe
client.on_message=on_message
client.connect(host,1883)
client.loop_start()
assert ready.wait(5)
with tempfile.NamedTemporaryFile(mode='w') as password:
    password.write('synthetic-only');password.flush()
    cfg=SimpleNamespace(host=host,port=1883,username='synthetic',password_file=password.name)
    plug=TasmotaMQTTPlug(cfg,device)
    assert asyncio.run(plug.get_state()) is False
    asyncio.run(plug.set_power(True))
    assert asyncio.run(plug.get_state()) is True
    asyncio.run(plug.set_power(False))
    assert asyncio.run(plug.get_state()) is False
assert received==['','ON','','OFF',''],received
client.disconnect();client.loop_stop()
print('Tasmota MQTT mock: query, ON, readback, OFF, readback passed')
