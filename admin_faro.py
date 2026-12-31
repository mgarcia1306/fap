"""Panel privado local de FARO. Demostración por defecto; --real sólo lectura.
Nunca enlaza a 0.0.0.0, nunca sirve secretos ni permite mutaciones de Supabase.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import hmac
import json
import math
import os
import secrets
from urllib.error import HTTPError
from urllib.parse import urlencode, parse_qs, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

FARO = "https://hgffemxgrfpmavwrijwf.supabase.co"
RADAR = "https://kqoxbbhazxlnqifzvfzh.supabase.co"
ASSETS = Path(__file__).parent/"admin"
CLIENT_COLUMNS = "rut_empresa,nombre_empresa,contacto,correo,region_empresa,cobertura_tipo,cobertura,rubros_macro,productos_estrella,exclusiones,monto_min,monto_max,plan,fecha_inicio,fecha_fin,estado,acepta_alertas,acepta_terminos,horarios_entrega"
ALERT_COLUMNS = "cliente_id,oportunidad_id,convocatoria,reapertura_id,estado_entrega,creada_at,resultado_at"
FEEDBACK_COLUMNS = "cliente_id,codigo,titulo,codigos_coincidentes,valor,motivo,respondida_at"
from entrega_piloto import PERMITIDOS, huella_destino
from laboratorio_faro import Laboratory, LabInputError

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise RuntimeError("Redirección no permitida")

def read_table(url,key,table,params):
    """GET exclusivamente, hosts y tablas fijos; no credenciales en URL."""
    allowed = {FARO:{"clientes","planes"}, RADAR:{"faro_alertas","faro_feedback","faro_candidatos"}}
    if url not in allowed or table not in allowed[url] or not key:raise ValueError("Fuente no permitida")
    headers={"apikey":key,"Accept":"application/json","Accept-Profile":"public"}
    if not key.startswith("sb_secret_"):headers["Authorization"]="Bearer "+key
    request=Request(url+"/rest/v1/"+table+"?"+urlencode(params),headers=headers,method="GET")
    with build_opener(NoRedirect()).open(request,timeout=15) as response:
        return json.load(response)

def pages(reader,url,key,table,params,cap):
    rows=[]
    while len(rows)<cap:
        n=min(200,cap-len(rows))
        result=reader(url,key,table,dict(params,limit=n,offset=len(rows)))
        if not isinstance(result,list) or len(result)>n:raise ValueError("Respuesta inválida")
        rows.extend(result)
        if len(result)<n:return rows,False
    overflow=reader(url,key,table,dict(params,limit=1,offset=cap))
    return rows,bool(overflow)

def dt(value):
    if not value:return None
    parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None

def resumen_valoraciones_informes(filas=None):
    """Contar informes valorados, no oportunidades ni visitas del enlace."""
    if filas is None:
        return {"disponible":False,"total":None,"por_valor":{}}
    counts={"1":0,"2":0,"3":0}
    seen=set()
    for f in filas:
        valor,cantidad=f.get("valor"),f.get("cantidad")
        if type(valor) is not int or valor not in (1,2,3) or valor in seen or type(cantidad) is not int or cantidad<0:
            raise ValueError("Resumen de valoraciones inválido")
        seen.add(valor)
        counts[str(valor)]=cantidad
    return {"disponible":True,"total":sum(counts.values()),"por_valor":counts}

def summarize(clients,alerts,feedback,now,*,demo=False,limits=None,feedback_available=True,valoraciones_informes=None):
    # Cuenta oportunidades/alertas, no mensajes, y sólo las filas conservadas.
    byclient=defaultdict(list); byfeedback=defaultdict(list)
    for a in alerts:byclient[a["cliente_id"]].append(a)
    for f in feedback:
        if f.get("valor") in ("util","no_corresponde") and f.get("respondida_at"):
            byfeedback[f["cliente_id"]].append(f)
    items=[]
    for c in clients:
        end,start=dt(c.get("fecha_fin")),dt(c.get("fecha_inicio"))
        raw=(c.get("estado") or "").casefold()
        state="vencido" if raw=="activo" and end and end<=now else raw
        if raw=="activo" and (not start or start>now or ((c.get("plan") or "").casefold() in ("gratuito","prueba","prueba gratuita") and not end)) and state!="vencido":state="no_vigente"
        accepted=[a for a in byclient[c["rut_empresa"]] if a["estado_entrega"]=="aceptada"]
        last=max((dt(a.get("resultado_at")) for a in accepted if dt(a.get("resultado_at"))),default=None)
        votes=byfeedback[c["rut_empresa"]]
        public={k:c.get(k) for k in CLIENT_COLUMNS.split(",") if k!="rut_empresa"}
        public.update(id=sha256(c["rut_empresa"].encode()).hexdigest()[:16],estado_efectivo=state,
            dias_restantes=max(0,math.ceil((end-now).total_seconds()/86400)) if end else None,
            piloto=huella_destino(c.get("correo")) in PERMITIDOS or (demo and c.get("piloto",False)),
            aceptadas=len(accepted),pendientes=sum(a["estado_entrega"]=="pendiente" for a in byclient[c["rut_empresa"]]),
            ultima_aceptada=last.isoformat() if last else None, valoraciones=len(votes),
            utiles=sum(v["valor"]=="util" for v in votes))
        items.append(public)
    # Votos sin cliente disponible no presentan identificadores, pero sí cuentan.
    votes=[f for fs in byfeedback.values() for f in fs]
    reasons=Counter(f["motivo"] for f in votes if f.get("motivo"))
    names={c["rut_empresa"]:c.get("nombre_empresa") for c in clients}
    recent=[dict({k:f.get(k) for k in FEEDBACK_COLUMNS.split(",") if k!="cliente_id"},
        empresa=names.get(f["cliente_id"],"Cliente no disponible")) for f in sorted(votes,key=lambda f:dt(f["respondida_at"]),reverse=True)[:20]]
    counts=Counter(c["estado_efectivo"] for c in items)
    return dict(demo=demo,actualizado_at=now.isoformat(),clientes=items,totales=dict(total=len(items),
        activos=counts["activo"],pendientes=counts["pendiente_activacion"],vencidos=counts["vencido"],
        aceptadas=sum(a["estado_entrega"]=="aceptada" for a in alerts),cola=sum(a["estado_entrega"]=="pendiente" for a in alerts)),
        entregas=dict(Counter(a["estado_entrega"] for a in alerts)),
        valoraciones=dict(disponible=feedback_available,total=len(votes),utiles=sum(f["valor"]=="util" for f in votes),
        motivos=dict(reasons),recientes=recent),valoraciones_informes=resumen_valoraciones_informes(valoraciones_informes),
        limites=limits or {},ventana_dias=30,historial_informes_disponible=False)

def attach_report_history(summary, clients, counts, history):
    """Asociar por RUT interno; exponer sólo proyección permitida y folio por cliente."""
    grouped = defaultdict(list)
    for row in history:
        # Lista explícita: un cambio accidental de SQL no revela IDs o tokens.
        report = {k: row.get(k) for k in ("numero", "cantidad", "plan", "estado",
                  "creado_at", "aceptado_at", "valor", "comentario", "respondida_at", "actualizada_at")}
        grouped[row["rut_cliente"]].append(report)
    stats = {row["rut_cliente"]: row for row in counts}
    for client, item in zip(clients, summary["clientes"]):
        rut = client["rut_empresa"]
        c = stats.get(rut, {})
        reports = grouped[rut]
        total = c.get("total", 0)
        item["informes"] = dict(total=total, aceptados=c.get("aceptados", 0),
            por_valor={"1": c.get("insatisfechos", 0), "2": c.get("medios", 0), "3": c.get("satisfechos", 0)},
            recientes=reports, parcial=len(reports)<total)
    summary["historial_informes_disponible"] = True


def load_real(reader=read_table, now=None):
    now=now or datetime.now(timezone.utc)
    client_key=os.environ.get("FARO_CLIENTES_SECRET_KEY")
    radar_key=os.environ.get("SUPABASE_SECRET_KEY")
    if not client_key or not radar_key or client_key==radar_key:raise RuntimeError("Credenciales separadas requeridas")
    clients,c_limit=pages(reader,FARO,client_key,"clientes",dict(select=CLIENT_COLUMNS,order="rut_empresa.asc"),1000)
    since=(now-timedelta(days=30)).isoformat()
    alerts,a_limit=pages(reader,RADAR,radar_key,"faro_alertas",dict(select=ALERT_COLUMNS,
        creada_at="gte."+since,order="creada_at.desc,cliente_id.asc,oportunidad_id.asc,convocatoria.asc,reapertura_id.asc"),10000)
    available=True
    try:
        feedback,f_limit=pages(reader,RADAR,radar_key,"faro_feedback",dict(select=FEEDBACK_COLUMNS,
            respondida_at="gte."+since,order="respondida_at.desc,token_hash.asc"),10000)
    except HTTPError as exc:
        if exc.code!=404:raise
        feedback,f_limit=[],False;available=False
    return summarize(clients,alerts,feedback,now,limits={"clientes":c_limit,"alertas":a_limit,"valoraciones":f_limit},feedback_available=available)

def demo_data(now=None):
    now=now or datetime.now(timezone.utc)
    iso=lambda d:(now+timedelta(days=d)).isoformat()
    companies=[("DEMO-1","Insumos Costa Azul","gratuito","activo","Insumos médicos",["Guantes de látex","Gasas estériles"],-12,18,True),
        ("DEMO-2","Ferretería Horizonte","pro","activo","Ferretería",["Pernos","Fijaciones","Herramientas"],-40,20,True),
        ("DEMO-3","Limpieza Boreal","gratuito","pendiente_activacion","Aseo y limpieza",["Detergente","Desinfectante"],None,None,False),
        ("DEMO-4","Oficina Sur Digital","premium","activo","Informática",["Computadores","Impresoras"],-30,None,False),
        ("DEMO-5","Servicios Valle","gratuito","activo","Mantención y reparación",["Reparación de bombas"],-32,-2,False)]
    clients=[]
    for id_,name,plan,state,rubro,products,start,end,pilot in companies:
        clients.append(dict(rut_empresa=id_,nombre_empresa=name,contacto="Contacto de prueba",
            correo=id_.lower()+"@example.invalid",region_empresa=14,cobertura_tipo="REGIONAL",cobertura=[14,10],
            rubros_macro=[rubro],productos_estrella=products,exclusiones=["Productos usados"],monto_min=None,monto_max=None,
            plan=plan,estado=state,fecha_inicio=iso(start) if start is not None else None,fecha_fin=iso(end) if end is not None else None,
            acepta_alertas=True,acepta_terminos=True,horarios_entrega=None,piloto=pilot))
    alerts=[]
    for i,(id_,qty) in enumerate((("DEMO-1",12),("DEMO-2",9),("DEMO-4",5),("DEMO-5",3))):
        for n in range(qty):
            alerts.append(dict(cliente_id=id_,estado_entrega="aceptada",creada_at=iso(-n),resultado_at=iso(-n)))
    alerts += [dict(cliente_id="DEMO-1",estado_entrega="pendiente",creada_at=iso(0),resultado_at=None)]*2
    votes=[dict(cliente_id="DEMO-1",codigo="DEMO-01",titulo="Materiales para curación",codigos_coincidentes=["42132201"],
                valor="util",motivo=None,respondida_at=iso(0)),
           dict(cliente_id="DEMO-2",codigo="DEMO-02",titulo="Herramientas de obra",codigos_coincidentes=[],
                valor="no_corresponde",motivo="ubicacion",respondida_at=iso(-1)),
           dict(cliente_id="DEMO-4",codigo="DEMO-03",titulo="Suministros de impresión",codigos_coincidentes=[],
                valor="util",motivo=None,respondida_at=iso(-2))]
    result = summarize(clients,alerts,votes,now,demo=True,valoraciones_informes=[dict(valor=3,cantidad=1)])
    attach_report_history(result, clients,
        [dict(rut_cliente="DEMO-1",total=2,aceptados=2,insatisfechos=0,medios=0,satisfechos=1)],
        [dict(rut_cliente="DEMO-1",numero="2",cantidad=4,plan="gratuito",estado="aceptado",
              creado_at=iso(0),aceptado_at=iso(0),valor=3,comentario="Ejemplo ficticio: oportunidades relevantes.",
              respondida_at=iso(0),actualizada_at=iso(0)),
         dict(rut_cliente="DEMO-1",numero="1",cantidad=2,plan="gratuito",estado="aceptado",
              creado_at=iso(-1),aceptado_at=iso(-1),valor=None)])
    return result

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass # No rutas, credenciales ni datos de clientes en logs.
    def _safe(self):
        return self.headers.get("Host")==self.server.host and urlsplit(self.path).netloc==""
    def _authenticated(self):
        if not self.server.real:return True
        try:
            cookie=SimpleCookie(self.headers.get("Cookie",""))
            return hmac.compare_digest(cookie["faro_session"].value.encode(),self.server.session.encode())
        except (KeyError,ValueError):return False
    def _send(self,status,body,typ="text/html; charset=utf-8",headers=None):
        self.send_response(status);self.send_header("Content-Type",typ)
        self.send_header("Cache-Control","no-store");self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff");self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    def do_GET(self):
        if not self._safe():return self._send(403,b"Forbidden")
        path=urlsplit(self.path).path
        if path=="/login":return self._send(200,(ASSETS/"login.html").read_bytes())
        if path=="/admin.css":return self._send(200,(ASSETS/"admin.css").read_bytes(),"text/css; charset=utf-8")
        if not self._authenticated():
            if path=="/":return self._send(303,b"",headers={"Location":"/login"})
            return self._send(401,b'{"error":"Acceso requerido"}',"application/json")
        if path=="/":
            return self._send(200,(ASSETS/"index.html").read_bytes())
        if path=="/admin.js":return self._send(200,(ASSETS/"admin.js").read_bytes(),"text/javascript; charset=utf-8")
        if path=="/laboratorio.js":
            return self._send(200,(ASSETS/"laboratorio.js").read_bytes(),"text/javascript; charset=utf-8")
        if path=="/api/laboratorio/catalogo":
            try:return self._json(200,self.server.lab.options())
            except LabInputError as exc:return self._json(400,{"error":str(exc)})
            except Exception:return self._json(503,{"error":"No se pudo cargar el catálogo local."})
        if path=="/api/resumen":
            try:
                data=self.server.loader()
                return self._send(200,json.dumps(data,ensure_ascii=False).encode(),"application/json; charset=utf-8")
            except Exception:
                return self._send(503,b'{"error":"No fue posible consultar las fuentes. Revisa la configuracion local."}',"application/json")
        return self._send(404,b"No disponible")
    def _json(self,status,payload):
        return self._send(status,json.dumps(payload,ensure_ascii=False,allow_nan=False).encode(),"application/json; charset=utf-8")
    def do_POST(self):
        if (not self._safe() or self.headers.get("Origin")!="http://"+self.server.host):
            return self._send(403,b"Forbidden")
        path=urlsplit(self.path).path
        if path=="/api/laboratorio/simular":
            if not self._authenticated():return self._json(401,{"error":"Acceso requerido"})
            try:
                size=int(self.headers.get("Content-Length","0"))
                if not 1<=size<=16384 or self.headers.get("Content-Type","").split(";")[0].strip().lower()!="application/json":
                    return self._json(400,{"error":"Solicitud inválida"})
                config=json.loads(self.rfile.read(size))
                return self._json(200,self.server.lab.run(config))
            except LabInputError as exc:return self._json(400,{"error":str(exc)})
            except (UnicodeError,json.JSONDecodeError,ValueError):return self._json(400,{"error":"Configuración o datos inválidos."})
            except Exception:return self._json(503,{"error":"No fue posible evaluar la muestra. Revisa las fuentes locales."})
        if path=="/logout" and self._authenticated():
            self.server.session=secrets.token_urlsafe(32)
            return self._send(303,b"",headers={"Location":"/login","Set-Cookie":"faro_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"})
        if path!="/login" or not self.server.real:return self._send(405,b"No permitido")
        try:
            size=int(self.headers.get("Content-Length","0"))
            if not 1<=size<=1024:raise ValueError()
            supplied=parse_qs(self.rfile.read(size).decode(),max_num_fields=2).get("password",[""])[0]
        except (ValueError,UnicodeError):return self._send(400,b"Solicitud invalida")
        if not hmac.compare_digest(supplied.encode(),self.server.password.encode()):return self._send(403,b"Clave incorrecta. Vuelve a /login.")
        return self._send(303,b"",headers={"Location":"/","Set-Cookie":"faro_session="+self.server.session+"; HttpOnly; SameSite=Strict; Path=/"})

def make_server(port=8765,real=False,loader=None,catalog_path=None,lab=None):
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    server.host=f"127.0.0.1:{server.server_port}"
    server.real=real;server.password=secrets.token_urlsafe(24);server.session=secrets.token_urlsafe(32)
    server.loader=loader or (load_real if real else demo_data)
    def radar_key():
        key=os.environ.get("SUPABASE_SECRET_KEY")
        client_key=os.environ.get("FARO_CLIENTES_SECRET_KEY")
        if not key or not client_key or key==client_key:raise RuntimeError("Credenciales separadas requeridas")
        return key
    server.lab=lab or Laboratory(real=real,reader=read_table,url=RADAR,key_provider=radar_key,catalog_path=catalog_path)
    return server

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--real",action="store_true",help="Lee datos de los dos proyectos mediante GET; no escribe")
    p.add_argument("--port",type=int,default=8765)
    p.add_argument("--catalogo",help="Ruta local a data/rubros_faro.json de faro-web, con SHA-256 fijado por el motor")
    args=p.parse_args()
    server=make_server(args.port,args.real,catalog_path=args.catalogo)
    print("FARO administración privada: http://"+server.host,flush=True)
    if args.real: print("Clave de sesión local (no compartir): "+server.password,flush=True)
    else:print("Demostración con datos ficticios; no hay acceso a Supabase.",flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=="__main__":main()
