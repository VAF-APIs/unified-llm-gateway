import os, re, time, logging
from collections import deque
from threading import Lock
from typing import Literal
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from pathlib import Path

app = FastAPI(title='VAF Unified LLM Gateway', version='0.1.0')
Provider = Literal['demo','gemini','openai','claude','ollama']
DEFAULTS = {'demo':'demo','gemini':'gemini-3.5-flash-lite','openai':'gpt-4o-mini','claude':'','ollama':'llama3.2'}
KEYS = {'gemini':'GEMINI_API_KEY','openai':'OPENAI_API_KEY','claude':'ANTHROPIC_API_KEY'}
records = deque(maxlen=500)
lock = Lock()
log = logging.getLogger('gateway')

class Target(BaseModel):
    provider: Provider = 'demo'
    model: str | None = Field(default=None,max_length=120)
    @field_validator('model')
    @classmethod
    def valid_model(cls,v):
        if v is not None and not re.fullmatch(r'[A-Za-z0-9_.:/-]+',v):
            raise ValueError('Invalid model identifier')
        return v

class Request(Target):
    prompt: str = Field(min_length=1,max_length=16000)
    max_tokens: int = Field(default=512,ge=1,le=4096)
    fallback: list[Target] = Field(default_factory=list,max_length=3)
    allow_fallback: bool = False
    @field_validator('prompt')
    @classmethod
    def nonblank(cls,v):
        if not v.strip(): raise ValueError('Prompt cannot be blank')
        return v

class ProviderError(Exception):
    def __init__(self,status,kind,transient=False):
        self.status,self.kind,self.transient=status,kind,transient


def resolve(t):
    model=t.model or os.getenv(('ANTHROPIC' if t.provider=='claude' else t.provider.upper())+'_MODEL') or DEFAULTS[t.provider]
    if t.provider=='demo': return 'demo'
    if not model or not re.fullmatch(r'[A-Za-z0-9_.:/-]+',model) or (t.provider=='gemini' and not re.fullmatch(r'[A-Za-z0-9_.-]+',model)):
        raise ProviderError(400,'invalid_or_missing_model')
    return model


def call_provider(t, req, model):
    p=t.provider
    if p=='demo': return 'Demo response (no AI model called): '+req.prompt[:500], None, None
    if os.getenv('ENABLE_LLM','false').lower()!='true': raise ProviderError(403,'provider_disabled')
    key=os.getenv(KEYS.get(p,''),'')
    if p in KEYS and not key: raise ProviderError(400,'missing_provider_key')
    h={}; payload={}
    if p=='gemini':
        url=f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
        h={'x-goog-api-key':key}; payload={'contents':[{'parts':[{'text':req.prompt}]}],'generationConfig':{'maxOutputTokens':req.max_tokens}}
    elif p=='openai':
        url='https://api.openai.com/v1/chat/completions'; h={'Authorization':'Bearer '+key}; payload={'model':model,'messages':[{'role':'user','content':req.prompt}],'max_completion_tokens':req.max_tokens}
    elif p=='claude':
        url='https://api.anthropic.com/v1/messages'; h={'x-api-key':key,'anthropic-version':'2023-06-01'}; payload={'model':model,'messages':[{'role':'user','content':req.prompt}],'max_tokens':req.max_tokens}
    else:
        url=os.getenv('OLLAMA_URL','http://127.0.0.1:11434').rstrip('/')+'/api/chat'; payload={'model':model,'messages':[{'role':'user','content':req.prompt}],'stream':False,'options':{'num_predict':req.max_tokens}}
    try:
        timeout=float(os.getenv('PROVIDER_TIMEOUT_SECONDS','90'))
        if not 1<=timeout<=180: raise ValueError()
    except ValueError: raise ProviderError(500,'invalid_timeout_configuration')
    try:
        r=httpx.post(url,headers=h,json=payload,timeout=httpx.Timeout(timeout,connect=min(10,timeout)),follow_redirects=False)
    except httpx.TimeoutException: raise ProviderError(504,'provider_timeout',True)
    except httpx.RequestError: raise ProviderError(502,'provider_network_error',True)
    if r.status_code>=300:
        status=r.status_code
        raise ProviderError(429 if status==429 else 502, f'upstream_http_{status}',status in (429,500,502,503,504))
    try:
        d=r.json()
        if p=='gemini':
            text='\n'.join(x['text'] for x in d['candidates'][0]['content']['parts'] if x.get('text') and not x.get('thought')); u=d.get('usageMetadata',{}); a,b=u.get('promptTokenCount'),u.get('candidatesTokenCount')
        elif p=='openai':
            text=d['choices'][0]['message']['content']; u=d.get('usage',{}); a,b=u.get('prompt_tokens'),u.get('completion_tokens')
        elif p=='claude':
            text='\n'.join(x['text'] for x in d['content'] if x.get('type')=='text'); u=d.get('usage',{}); a,b=u.get('input_tokens'),u.get('output_tokens')
        else:
            text=d['message']['content']; a,b=d.get('prompt_eval_count'),d.get('eval_count')
        if not isinstance(text,str) or not text.strip(): raise ValueError()
        return text,a,b
    except (KeyError,IndexError,TypeError,ValueError,AttributeError): raise ProviderError(502,'empty_or_invalid_provider_response')

@app.get('/')
def home(): return FileResponse(Path(__file__).with_name('index.html'))

@app.get('/health')
def health(): return {'status':'ok','version':'0.1.0'}

@app.get('/v1/providers')
def providers():
    return [{'provider':p,'model':os.getenv(('ANTHROPIC' if p=='claude' else p.upper())+'_MODEL') or m,'enabled':p=='demo' or (os.getenv('ENABLE_LLM','false').lower()=='true' and (p=='ollama' or bool(os.getenv(KEYS.get(p,'')))))} for p,m in DEFAULTS.items()]

@app.post('/v1/generate')
def generate(req:Request):
    if req.fallback and not req.allow_fallback: raise HTTPException(400,'Explicit fallback consent is required')
    targets=[req]+req.fallback; attempts=[]
    for t in targets:
        started=time.monotonic(); model=None
        try:
            model=resolve(t); answer,a,b=call_provider(t,req,model)
            item={'provider':t.provider,'model':model,'status':'success','latency_ms':round((time.monotonic()-started)*1000),'input_tokens':a,'output_tokens':b}
            with lock: records.append(item)
            attempts.append(item)
            return {'text':answer,**item,'attempts':attempts,'fallback_used':len(attempts)>1}
        except ProviderError as e:
            item={'provider':t.provider,'model':model,'status':e.kind,'latency_ms':round((time.monotonic()-started)*1000),'input_tokens':None,'output_tokens':None}
            with lock: records.append(item)
            attempts.append(item); log.warning('provider=%s error=%s',t.provider,e.kind)
            if not e.transient or t is targets[-1]: raise HTTPException(e.status,{'error':e.kind,'attempts':attempts})

@app.get('/v1/metrics')
def metrics():
    with lock: rows=list(records)
    return {'window':'last 500 attempts, process-local','attempts':len(rows),'successful':sum(r['status']=='success' for r in rows),'input_tokens_reported':sum(r['input_tokens'] or 0 for r in rows),'output_tokens_reported':sum(r['output_tokens'] or 0 for r in rows),'recent':rows[-20:]}
