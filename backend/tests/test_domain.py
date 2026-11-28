import json
from datetime import datetime, timedelta, timezone
import pytest
from printrelay.domain import PrinterState, normalize
UTC = timezone.utc
T = datetime(2026, 1, 1, tzinfo=UTC)

def obs(state, at, retained=False, connected=True):
    payload = {'printer_serial':'serial-1','timestamp':at.isoformat(),'connected':connected,'state':state,'progress':35}
    return normalize('bambuddy/printers/serial-1/status',json.dumps(payload).encode(),retained,at,{'serial-1':'p1'})

def test_retained_idle_cannot_authorize_off():
    s=PrinterState()
    assert not s.apply(obs('IDLE',T,True),T,1800,1800)
    assert s.demands_on(T+timedelta(hours=1),120,10)

def test_duplicate_terminal_does_not_extend_cooldown():
    s=PrinterState()
    s.apply(obs('RUNNING',T),T,1800,1800)
    t=T+timedelta(minutes=1)
    s.apply(obs('FINISH',t),t,1800,1800)
    end=s.cooldown_until
    t2=t+timedelta(seconds=20)
    s.apply(obs('FINISH',t2),t2,1800,1800)
    assert s.cooldown_until==end
    s.apply(obs('IDLE',t2+timedelta(seconds=1)),t2+timedelta(seconds=1),1800,1800)
    s.apply(obs('IDLE',t2+timedelta(seconds=12)),t2+timedelta(seconds=12),1800,1800)
    assert s.demands_on(t2+timedelta(seconds=12),120,10)
    assert not s.demands_on(end+timedelta(seconds=1),3600,10)

def test_disconnection_inhibits_off_after_expiry():
    s=PrinterState()
    s.apply(obs('IDLE',T),T,1800,0)
    s.apply(obs('IDLE',T+timedelta(seconds=11)),T+timedelta(seconds=11),1800,0)
    assert not s.demands_on(T+timedelta(seconds=12),120,10)
    assert s.demands_on(T+timedelta(seconds=200),120,10)
    s.apply(obs('IDLE',T+timedelta(seconds=201),connected=False),T+timedelta(seconds=201),1800,0)
    assert s.demands_on(T+timedelta(seconds=202),120,10)

def test_invalid_identity_and_progress():
    data={'printer_serial':'different','connected':True,'state':'IDLE','timestamp':T.isoformat()}
    with pytest.raises(ValueError): normalize('bambuddy/printers/serial-1/status',json.dumps(data).encode(),False,T,{'serial-1':'p1'})
    data['printer_serial']='serial-1';data['progress']=float('nan')
    with pytest.raises(ValueError): normalize('bambuddy/printers/serial-1/status',json.dumps(data).encode(),False,T,{'serial-1':'p1'})

def test_recovery_needs_new_idle_confirmation():
    s=PrinterState()
    s.apply(obs('IDLE',T),T,1800,0)
    s.apply(obs('IDLE',T+timedelta(seconds=11)),T+timedelta(seconds=11),1800,0)
    assert not s.demands_on(T+timedelta(seconds=12),120,10)
    fresh=T+timedelta(seconds=200)
    s.apply(obs('IDLE',fresh),fresh,1800,0)
    assert s.demands_on(fresh,120,10)
    s.apply(obs('IDLE',fresh+timedelta(seconds=11)),fresh+timedelta(seconds=11),1800,0)
    assert not s.demands_on(fresh+timedelta(seconds=11),120,10)

def test_missed_terminal_still_creates_cooldown():
    s=PrinterState()
    s.apply(obs('RUNNING',T),T,1800,0)
    t=T+timedelta(minutes=5)
    s.apply(obs('IDLE',t),t,1800,0)
    assert s.cooldown_until==t+timedelta(minutes=30)

def test_idle_heating_demands_on():
    data={'printer_serial':'serial-1','connected':True,'state':'IDLE','timestamp':T.isoformat(), 'temperatures':{'nozzle_target':220}}
    o=normalize('bambuddy/printers/serial-1/status',json.dumps(data).encode(),False,T,{'serial-1':'p1'})
    assert o.activity=='preparing'
