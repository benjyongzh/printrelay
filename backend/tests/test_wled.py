import asyncio
import httpx
from printrelay.drivers import WLED

def test_progress_segments(monkeypatch):
    payloads=[]
    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,url,json):
            payloads.append(json)
            return httpx.Response(200,request=httpx.Request('POST',url))
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs: Client())
    led=WLED('192.0.2.1',60,128)
    asyncio.run(led.render('printing',65))
    assert payloads[-1]['seg'][0]['stop']==39
    assert payloads[-1]['seg'][1]['start']==39
    asyncio.run(led.render('printing',0))
    assert payloads[-1]['seg'][0]['on'] is False
    asyncio.run(led.render('printing',100))
    assert payloads[-1]['seg'][1]['on'] is False
