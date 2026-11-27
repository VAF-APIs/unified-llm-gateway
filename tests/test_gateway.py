import importlib
import httpx, pytest
from fastapi.testclient import TestClient
m=importlib.import_module('app.main')
c=TestClient(m.app)
@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setenv('ENABLE_LLM','true')
    for key in m.KEYS.values(): monkeypatch.setenv(key,'fake-test-key')
    m.records.clear()

def send(provider='demo',**kw): return c.post('/v1/generate',json={'provider':provider,'prompt':'Hello',**kw})
def test_demo():
    r=send(); assert r.status_code==200 and r.json()['input_tokens'] is None
@pytest.mark.parametrize('path',['/','/health','/v1/providers','/v1/metrics','/docs'])
def test_routes(path): assert c.get(path).status_code==200
@pytest.mark.parametrize('provider,body,model',[('gemini',{'candidates':[{'content':{'parts':[{'text':'hello'}]}}],'usageMetadata':{'promptTokenCount':2,'candidatesTokenCount':3}},'gemini-3.5-flash-lite'),('openai',{'choices':[{'message':{'content':'hello'}}],'usage':{'prompt_tokens':2,'completion_tokens':3}},'gpt-4o-mini'),('claude',{'content':[{'type':'text','text':'hello'}],'usage':{'input_tokens':2,'output_tokens':3}},'test-model'),('ollama',{'message':{'content':'hello'},'prompt_eval_count':2,'eval_count':3},'llama3.2')])
def test_adapters(monkeypatch,provider,body,model):
    def post(url,**kw):
        assert kw['json'] and kw['follow_redirects'] is False
        if provider=='gemini': assert kw['headers']['x-goog-api-key']=='fake-test-key' and model in url
        return httpx.Response(200,json=body)
    monkeypatch.setattr(m.httpx,'post',post)
    r=send(provider,model=model); assert r.status_code==200 and r.json()['text']=='hello' and r.json()['input_tokens']==2
    assert c.get('/v1/metrics').json()['output_tokens_reported']==3

def test_disabled(monkeypatch):
    monkeypatch.setenv('ENABLE_LLM','false'); assert send('gemini').status_code==403

def test_missing_key(monkeypatch):
    monkeypatch.delenv('GEMINI_API_KEY'); assert send('gemini').status_code==400

def test_timeout(monkeypatch):
    def post(*a,**kw): raise httpx.ReadTimeout('secret')
    monkeypatch.setattr(m.httpx,'post',post); r=send('gemini'); assert r.status_code==504 and 'secret' not in r.text

def test_fallback(monkeypatch):
    monkeypatch.setattr(m.httpx,'post',lambda *a,**kw:httpx.Response(503))
    r=send('gemini',fallback=[{'provider':'demo'}],allow_fallback=True); assert r.status_code==200 and r.json()['fallback_used'] and len(r.json()['attempts'])==2

def test_consent(): assert send(fallback=[{'provider':'gemini'}]).status_code==400

def test_no_fallback_on_auth(monkeypatch):
    monkeypatch.setattr(m.httpx,'post',lambda *a,**kw:httpx.Response(401,text='secret'))
    r=send('gemini',fallback=[{'provider':'demo'}],allow_fallback=True); assert r.status_code==502 and 'secret' not in r.text

def test_invalid_prompt(): assert c.post('/v1/generate',json={'prompt':'   '}).status_code==422

def test_invalid_gemini_model(): assert send('gemini',model='../../test').status_code==400

def test_empty_response(monkeypatch):
    monkeypatch.setattr(m.httpx,'post',lambda *a,**kw:httpx.Response(200,json={}))
    assert send('gemini').status_code==502
