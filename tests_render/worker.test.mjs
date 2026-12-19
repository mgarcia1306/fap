import {test} from 'node:test';
import assert from 'node:assert/strict';
import worker from '../cloudflare/faro-admin.mjs';
const ORIGIN='https://faro-admin.faro-radar.workers.dev';
const env={FARO_RENDER_ORIGIN:'https://faro-prueba.onrender.com',FARO_PROXY_SECRET:'X'.repeat(43)};
const req=(path,options={})=>new Request(ORIGIN+path, options);
const token={'Cf-Access-Jwt-Assertion':'token-ficticio'};
const ctx={access:{}};
const call=(request, config=env)=>worker.fetch(request,config,ctx);
test('no invoca Render sin token, configuración segura o ruta permitida', async t=>{
  const fetchMock=t.mock.method(globalThis,'fetch',()=>{throw Error('No contactar origen')});
  assert.equal((await call(req('/'),env)).status,403);
  assert.equal((await worker.fetch(req('/',{headers:token}),env,{})).status,403);
  assert.equal((await call(req('/',{headers:token}),{})).status,503);
  assert.equal((await call(req('/api/resumen',{method:'POST',headers:token,body:'{}'}),env)).status,404);
  assert.equal((await call(req('/login',{headers:token}),env)).status,404);
  assert.equal(fetchMock.mock.callCount(),0);
});
test('proxy fijo sustituye secretos ajenos y elimina cookies y query',async t=>{
  const fake=t.mock.method(globalThis,'fetch',async (url,opt)=>{
    assert.equal(url.href,env.FARO_RENDER_ORIGIN+'/api/resumen');
    assert.equal(opt.headers.get('X-FARO-Proxy-Secret'),env.FARO_PROXY_SECRET);
    assert.equal(opt.headers.get('Cf-Access-Jwt-Assertion'),token['Cf-Access-Jwt-Assertion']);
    assert.equal(opt.headers.get('Cookie'),null);assert.equal(opt.headers.get('Authorization'),null);
    assert.equal(opt.redirect,'manual');
    return new Response('ok',{headers:{'Set-Cookie':'interna=1','Cache-Control':'public'}});
  });
  const r=await call(req('/api/resumen?arbitrario=1',{headers:{...token,Cookie:'a=1',Authorization:'cadena','X-FARO-Proxy-Secret':'falso'}}),env);
  assert.equal(r.status,200); assert.equal(r.headers.get('Set-Cookie'),null);assert.equal(r.headers.get('Cache-Control'),'no-store');
  assert.equal(await r.text(),'ok');assert.equal(fake.mock.callCount(),1);
});
test('POST sólo desde el mismo origen, cuerpo acotado y bytes transferidos',async t=>{
  const fake=t.mock.method(globalThis,'fetch',async (url,opt)=>{
    assert.equal(url.pathname,'/api/laboratorio/simular');assert.equal(opt.headers.get('Origin'),ORIGIN);
    assert.equal(new TextDecoder().decode(opt.body),'{}');return new Response('ok');
  });
  const post=(body,origin=ORIGIN)=>req('/api/laboratorio/simular',{method:'POST',headers:{...token,Origin:origin,'Content-Type':'application/json'},body});
  assert.equal((await call(post('{}','https://evil.example'),env)).status,403);
  assert.equal((await call(post('x'.repeat(16385)),env)).status,400);
  assert.equal((await call(post('{}'),env)).status,200);
  assert.equal(fake.mock.callCount(),1);
});
test('no permite redirecciones de Render',async t=>{
  t.mock.method(globalThis,'fetch',async ()=>new Response(null,{status:302,headers:{Location:env.FARO_RENDER_ORIGIN}}));
  const r=await call(req('/',{headers:token}),env);assert.equal(r.status,502);assert.equal(r.headers.get('Location'),null);
});
