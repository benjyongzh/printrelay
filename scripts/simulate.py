"""Synthetic lifecycle through the production normalizer and state machine. No MQTT or outputs."""
import json
from datetime import datetime,timedelta,timezone
from printrelay.domain import PrinterState,normalize

now=datetime(2026,1,1,tzinfo=timezone.utc)
s=PrinterState()
for seconds,raw in ((0,'RUNNING'),(60,'PAUSE'),(120,'RUNNING'),(180,'FINISH'),(190,'IDLE'),(201,'IDLE')):
    t=now+timedelta(seconds=seconds)
    data={'printer_serial':'synthetic-serial','timestamp':t.isoformat(),'connected':True,'state':raw,'progress':50}
    obs=normalize('bambuddy/printers/synthetic-serial/status',json.dumps(data).encode(),False,t,{'synthetic-serial':'demo'})
    s.apply(obs,t,1800,1800)
    print(f'{seconds:4}s  {s.activity:10}  exhaust_required={s.demands_on(t,120,10)}')
assert s.cooldown_until==now+timedelta(seconds=1980)
assert s.demands_on(now+timedelta(seconds=201),120,10)
print('Synthetic cooldown deadline:',s.cooldown_until.isoformat())
