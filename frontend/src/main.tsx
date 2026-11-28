import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

type Printer = {activity:string,progress:number|null,last_live:string|null,cooldown_until:string|null,fault:string|null};
type Exhaust = {desired_on:boolean,observed_on:boolean|null,override:string,override_until:string|null,error:string|null};
type ConfigResponse = {revision:number,config:{exhausts:{id:string,cooldown_seconds:number,stale_after_seconds:number,idle_confirmation_seconds:number,recovery_cooldown_seconds:number}[]}};
type Snapshot = {mode:string,mqtt_connected:boolean,source_online:boolean|null,printers:Record<string,Printer>,exhausts:Record<string,Exhaust>,events:{at:string,kind:string,detail:string}[]};

function App(){
  const [data,setData]=useState<Snapshot|null>(null);
  const [settings,setSettings]=useState<ConfigResponse|null>(null);
  const [drafts,setDrafts]=useState<Record<string,number>>({});
  const [error,setError]=useState('');
  const [reasons,setReasons]=useState<Record<string,string>>({});
  const [minutes,setMinutes]=useState<Record<string,number>>({});
  async function refresh(){
    try {
      const [response,configResponse]=await Promise.all([fetch('/api/v1/snapshot'),fetch('/api/v1/config')]);
      if(!response.ok || !configResponse.ok) throw Error(`HTTP ${response.status}/${configResponse.status}`);
      setData(await response.json());
      const nextSettings=await configResponse.json() as ConfigResponse;
      setSettings(nextSettings);
      setDrafts(previous=>{const next={...previous};for(const item of nextSettings.config.exhausts)if(!(item.id in next))next[item.id]=item.cooldown_seconds;return next});
      setError('');
    } catch(e){setError(String(e))}
  }
  useEffect(()=>{
    refresh();
    const timer=setInterval(refresh,3000);
    const socket=new WebSocket(`wss://${window.location.host}/api/v1/ws`);
    socket.onmessage=event=>{try{setData(JSON.parse(event.data) as Snapshot)}catch{}};
    return()=>{clearInterval(timer);socket.close()};
  },[]);
  async function command(id:string,action:string,body?:unknown){
    try {
      const response=await fetch(`/api/v1/exhausts/${encodeURIComponent(id)}/${action}`,{
        method:'POST',headers:body?{'Content-Type':'application/json'}:undefined,body:body?JSON.stringify(body):undefined
      });
      if(!response.ok){const detail=await response.json().catch(()=>({detail:`HTTP ${response.status}`}));throw Error(String(detail.detail))}
      await refresh();
    } catch(e){setError(String(e))}
  }
  async function saveCooldown(id:string){
    if(!settings)return;
    const value=drafts[id];
    if(!Number.isInteger(value) || value<0 || value>86400){setError('Cooldown must be 0–86400 seconds.');return}
    try{
      const response=await fetch('/api/v1/config/exhaust',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision:settings.revision,exhaust_id:id,cooldown_seconds:value})});
      if(!response.ok){const detail=await response.json();throw Error(String(detail.detail))}
      await refresh();
    }catch(e){setError(String(e))}
  }
  function maintenanceOff(id:string){
    const reason=(reasons[id]||'').trim();
    const duration=minutes[id]||5;
    if(reason.length<8){setError('Maintenance OFF requires a reason of at least 8 characters.');return}
    if(!window.confirm(`Temporarily turn ${id} OFF for ${duration} minutes? This bypasses the safety demand.`))return;
    command(id,'force-off',{reason,minutes:duration});
  }
  return <main>
    <header><h1>PrintRelay</h1><p>Local printer exhaust monitoring</p></header>
    {error&&<p role="alert" className="error">{error}</p>}
    {!data?<p>Loading…</p>:<>
      <section className="summary"><span>Mode: <strong>{data.mode}</strong></span><span>MQTT: <strong>{data.mqtt_connected?'Connected':'Disconnected'}</strong></span><span>Bambuddy: <strong>{data.source_online===null?'Unverified':data.source_online?'Online':'Offline'}</strong></span></section>
      {data.mode==='observe'&&<p className="notice">Observe mode: physical outputs are disabled.</p>}
      <h2>Printers</h2><div className="cards">{Object.entries(data.printers).map(([id,p])=><article key={id}>
        <h3>{id}</h3><p className="value">{p.activity}</p>
        <p>Progress: {p.progress==null?'Unknown':`${p.progress}%`}</p>
        <p>Last live: {p.last_live?new Date(p.last_live).toLocaleString():'Never'}</p>
        <p>Cooldown until: {p.cooldown_until?new Date(p.cooldown_until).toLocaleString():'None'}</p>
        {p.fault&&<p className="error">{p.fault}</p>}
      </article>)}</div>
      <h2>Exhausts</h2><div className="cards">{Object.entries(data.exhausts).map(([id,e])=><article key={id}>
        <h3>{id}</h3><p className="value">{e.override==='FORCE_OFF'?'Maintenance OFF':e.desired_on?'ON required':'OFF permitted'}</p>
        <p>Relay observed: {e.observed_on===null?'Unknown':e.observed_on?'ON':'OFF'}</p>
        <p>Override: {e.override}{e.override_until?` until ${new Date(e.override_until).toLocaleString()}`:''}</p>
        {e.error&&<p className="error">{e.error}</p>}
        <div className="actions"><button onClick={()=>command(id,'force-on')}>Force ON</button><button onClick={()=>command(id,'auto')}>AUTO</button></div>
        <div className="maintenance"><h4>Maintenance OFF</h4><p>Temporarily bypasses the safety demand. Automatically expires after 15 minutes or less; restart cancels it.</p>
          <label>Reason <input value={reasons[id]||''} maxLength={300} onChange={event=>setReasons({...reasons,[id]:event.target.value})}/></label>
          <label>Minutes <input type="number" min="1" max="15" value={minutes[id]||5} onChange={event=>setMinutes({...minutes,[id]:Number(event.target.value)})}/></label>
          <button className="danger" onClick={()=>maintenanceOff(id)}>Request maintenance OFF</button>
        </div>
      </article>)}</div>
      <h2>Configuration</h2><p>Timer changes are saved in SQLite and require observe mode. Existing cooldown deadlines are preserved.</p>
      <div className="cards">{settings?.config.exhausts.map(item=><article key={item.id}>
        <h3>{item.id}</h3><p>Revision {settings.revision}</p>
        <label>Cooldown seconds <input type="number" min="0" max="86400" value={drafts[item.id]??item.cooldown_seconds} onChange={event=>setDrafts({...drafts,[item.id]:Number(event.target.value)})}/></label>
        <p>Stale after {item.stale_after_seconds}s · idle confirmation {item.idle_confirmation_seconds}s · recovery cooldown {item.recovery_cooldown_seconds}s</p>
        <button disabled={data.mode!=='observe'} onClick={()=>saveCooldown(item.id)}>Save cooldown</button>
      </article>)}</div>
      <h2>Recent events</h2><ul>{data.events.map((event,index)=><li key={index}>{new Date(event.at).toLocaleString()} · {event.kind} · {event.detail}</li>)}</ul>
    </>}
  </main>
}

createRoot(document.getElementById('root')!).render(<App/>);
