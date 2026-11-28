import os,sys,time,threading
from pathlib import Path
import paho.mqtt.client as mqtt

host=os.getenv('MQTT_HOST','mqtt-broker')
password=Path('/run/secrets/mqtt_password').read_text().strip()

def client(name='printrelay',password_override=None):
    ready=threading.Event(); result=[]
    c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,protocol=mqtt.MQTTv5)
    if name: c.username_pw_set(name,password if password_override is None else password_override)
    def connected(client,userdata,flags,reason,properties): result.append(reason);ready.set()
    c.on_connect=connected
    c.connect(host,1883,keepalive=10)
    c.loop_start()
    assert ready.wait(5)
    return c,result[0]

mode=sys.argv[1]
if mode=='auth':
    c,reason=client();assert reason==0;c.disconnect();c.loop_stop()
    c,reason=client(password_override='wrong-password');assert reason!=0;c.disconnect();c.loop_stop()
    c,reason=client(name=None);assert reason!=0;c.disconnect();c.loop_stop()
    print('authorized login succeeds; wrong and anonymous logins denied')
elif mode=='write':
    c,reason=client();assert reason==0
    event=threading.Event(); codes=[]
    def published(client,userdata,mid,reason,properties): codes.append(reason);event.set()
    c.on_publish=published
    c.publish('printrelay/broker-test',b'persistence-check',qos=1,retain=True)
    assert event.wait(5) and not codes[-1].is_failure, codes[-1]
    event.clear();c.publish('bambuddy/status',b'illegal',qos=1,retain=False)
    assert event.wait(5) and codes[-1].is_failure, codes[-1]
    c.disconnect();c.loop_stop();print('retained test written; unauthorized Bambuddy publish denied')
elif mode in ('read','clear'):
    c,reason=client();assert reason==0
    event=threading.Event();messages=[]
    def received(client,userdata,msg): messages.append(msg);event.set()
    c.on_message=received;c.subscribe('printrelay/broker-test',qos=1)
    assert event.wait(5) and messages[-1].payload==b'persistence-check' and messages[-1].retain
    if mode=='clear':
        done=threading.Event()
        def published(client,userdata,mid,reason,properties): done.set()
        c.on_publish=published
        c.publish('printrelay/broker-test',b'',qos=1,retain=True)
        assert done.wait(5)
    c.disconnect();c.loop_stop();print('retained test survived' if mode=='read' else 'retained test cleared')
else: raise ValueError(mode)
