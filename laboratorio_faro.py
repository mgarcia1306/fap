"""Laboratorio privado de FARO: compara señales, nunca consulta ChileCompra ni escribe."""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
import re
from decimal import Decimal
from threading import Lock
from time import monotonic

from matching_alertas import prioridad, evaluar, productos_coincidentes, excluido, coincide, palabras, codigo_coincide, normalizar
from perfiles_alertas import (construir_catalogo, aplicar_catalogo, perfil_comercial,
                             CATALOGO_SHA256, CATALOGO_COMMIT, CHILE)
from monitor_supabase import fecha_chile

COLUMNAS = ("id,codigo,titulo,region_codigo,fecha_cierre,elegible_alerta,convocatoria,"
            "productos_solicitados,descripcion,monto,moneda,reapertura_id,organismo")
CAP = 5000
MAX_SAMPLE = 30
GENERICAS = frozenset(w for t in ("adquisición","compra","materiales","insumos","suministros","solicitud",
             "servicios","varios","requerimiento","cotización","productos","adquirir") for w in palabras(t))

class LabInputError(ValueError):
    pass

def catalogo_local(path=None):
    root = Path(__file__).resolve().parent
    choices = [Path(path)] if path else [
        root.parent/"faro-web"/"data"/"rubros_faro.json",
        root.parent/"web"/"data"/"rubros_faro.json",
    ]
    p = next((p for p in choices if p.is_file()),None)
    if p is None:
        raise LabInputError("Indica --catalogo con la ruta del catálogo v4 de faro-web.")
    data = p.read_bytes()
    if len(data)>100000 or sha256(data).hexdigest()!=CATALOGO_SHA256:
        raise LabInputError("El catálogo local no coincide con la versión fijada por el motor. Revisa las versiones.")
    content=json.loads(data)
    groups=[dict(nombre=g["nombre"],rubros=[dict(id=r["id"],nombre=r["nombre"]) for r in g["rubros"]])
            for g in content["grupos"]]
    return construir_catalogo(data), groups, content["version"]

def _terms(value, name, max_n=20):
    if not isinstance(value,list) or len(value)>max_n or any(not isinstance(v,str) or not v.strip() or len(v)>120 for v in value):
        raise LabInputError(f"{name}: usa hasta {max_n} valores de máximo 120 caracteres.")
    return list(dict.fromkeys(v.strip() for v in value))

def _amount(value):
    if value is None or value=="":return None
    if type(value) is not int or not 0<=value<=10**12:
        raise LabInputError("Los montos deben ser enteros CLP entre 0 y un billón.")
    return value

def create_profile(config, catalog, now):
    permitted={"rubros","productos","exclusiones","regiones","monto_min","monto_max","alternativas","refresh"}
    if not isinstance(config,dict) or set(config)-permitted:raise LabInputError("Configuración no reconocida.")
    rubros=_terms(config.get("rubros",[]),"Rubros")
    products=_terms(config.get("productos",[]),"Productos")
    exclusions=_terms(config.get("exclusiones",[]),"Exclusiones")
    alternatives=_terms(config.get("alternativas",[]),"Señales propuestas")
    regs=config.get("regiones",[])
    if not isinstance(regs,list) or len(regs)>16 or any(type(r) is not int or not 1<=r<=16 for r in regs):
        raise LabInputError("Cobertura regional no válida.")
    if "refresh" in config and type(config["refresh"]) is not bool:raise LabInputError("Actualización no válida.")
    lo,hi=_amount(config.get("monto_min")),_amount(config.get("monto_max"))
    if lo is not None and hi is not None and lo>hi:raise LabInputError("El monto mínimo supera el máximo.")
    # Exacto contrato de la fuente de perfiles, sin construir un cliente persistente.
    raw=dict(rut_empresa="LAB-FICTICIO",estado="activo",plan="premium",fecha_inicio=(now-timedelta(days=1)).isoformat(),
        fecha_fin=None,acepta_terminos=True,acepta_alertas=True,cobertura_tipo="REGIONAL" if regs else "NACIONAL",
        cobertura=sorted(set(regs)),rubros_macro=rubros,productos_estrella=products,exclusiones=exclusions,
        monto_min=lo,monto_max=hi,horarios_entrega=None)
    base=perfil_comercial(raw,now,{"premium":None})
    if base is None:raise LabInputError("Indica al menos un producto, servicio o código UNSPSC explícito; un rubro solo no basta.")
    aplicar_catalogo(base,catalog)
    variant=deepcopy(base)
    variant["senales_rubro"]=tuple(dict.fromkeys((*base.get("senales_rubro",()),*alternatives)))
    return base,variant,alternatives

def explain(profile,row,now):
    """La prioridad y el match salen del motor real; las causas son diagnósticos, no decisiones."""
    checks=[]
    def add(label,ok): checks.append(dict(label=label,ok=bool(ok)))
    add("Perfil comercial activo",profile.get("activo"))
    add("Oportunidad elegible y llamado conocido",row.get("elegible_alerta") and str(row.get("convocatoria")) in ("1","2"))
    close=fecha_chile(row["fecha_cierre"])
    add("Cierre posterior al corte (hora de Chile)",close>now)
    add("Región compatible",not profile.get("regiones") or row.get("region_codigo") in profile["regiones"])
    add("Sin exclusiones en título",not excluido(profile,[row.get("titulo")]))
    limit=profile.get("monto_min") or profile.get("monto_max") is not None
    amount_ok=True
    if limit:
        if row.get("monto") is None or row.get("moneda")!="CLP":amount_ok=False
        else:
            amount=Decimal(str(row["monto"]))
            amount_ok=not ((profile.get("monto_min") and amount<Decimal(str(profile["monto_min"]))) or
                           (profile.get("monto_max") is not None and amount>Decimal(str(profile["monto_max"]))))
    add("Monto compatible"+(" (sin filtro)" if not limit else ""),amount_ok)
    level=prioridad(profile,row)
    words=palabras(row.get("titulo"))
    signals=dict(productos=[t for t in profile.get("terminos",[]) if coincide(t,words)],
                 rubros=[t for t in profile.get("rubros",[]) if coincide(t,words)],
                 alternativas=[t for t in profile.get("senales_rubro",[]) if coincide(t,words)],
                 parciales=[t for t in profile.get("terminos",[]) if palabras(t)&words],
                 codigos=[c for c in profile.get("unspsc",[]) if any(codigo_coincide(w,c) for w in words)])
    has_detail=row.get("productos_solicitados") is not None
    matched=False; lines=[]
    if level<0 or any(not c["ok"] for c in checks):
        state="descartada"
    elif not has_detail:
        state="pendiente_detalle" if level>0 else "sin_senal"
    elif not row["productos_solicitados"]:
        state="detalle_vacio"
    else:
        p=row["productos_solicitados"]
        texts=[" ".join(str(x.get(k) or "") for k in ("nombre_producto","nombre","descripcion","especificaciones")) for x in p]
        add("Sin exclusiones en el detalle",not excluido(profile,[row.get("descripcion"),*texts]))
        matched=evaluar(profile,row,row)
        add("Producto/categoría compatibles en la ficha",matched)
        state="coincidencia" if matched else "no_coincide"
        if matched:
            lines=[dict(codigo=x.get("codigo_producto"),nombre=x.get("nombre_producto") or x.get("nombre") or x.get("descripcion"))
                   for x in productos_coincidentes(profile,row)][:20]
    return dict(estado=state,prioridad=level,detalle=has_detail,checks=checks,senales=signals,
                coincidentes=lines,fecha_cierre=close.isoformat())

def evidence_terms(results,profile):
    """Extrae frases de títulos con detalle compatible y señal 0. No afirma sinonimia."""
    generic=GENERICAS | set().union(*(palabras(x) for x in ("diversos","general","generales","kit","unidad","departamento","municipal","municipalidad","licitación","orden","cotizar")))
    phrases=Counter()
    eligible=[r for r in results if r["antes"]["estado"] in ("coincidencia","no_coincide","sin_senal","pendiente_detalle")]
    known={normalizar(t) for k in ("terminos","rubros","senales_rubro") for t in profile.get(k,[])}
    for r in eligible:
        if not r["cache_sin_titulo"]:continue
        tokens=re.findall(r"[a-z]+",normalizar(r["titulo"]))
        for n in (2,3):
            candidates={" ".join(tokens[i:i+n]) for i in range(len(tokens)-n+1)
                        if all(len(t)>=3 and palabras(t) and not (palabras(t)&generic) for t in tokens[i:i+n])}
            phrases.update(t for t in candidates if t not in known)
    # Acotar coste antes de revisar todo el universo de títulos.
    shortlist=sorted(phrases,key=lambda t:(-phrases[t],-len(t.split()),t))[:40]
    words=[(r,palabras(r["titulo"])) for r in eligible]
    suggestions=[]
    for phrase in shortlist:
        hits=[r for r,w in words if coincide(phrase,w)]
        yes=[r for r in hits if r["antes"]["estado"]=="coincidencia"]
        no=[r for r in hits if r["antes"]["estado"]=="no_coincide"]
        unknown=[r for r in hits if r["antes"]["estado"]=="sin_senal"]
        if not yes or not unknown:continue
        suggestions.append(dict(termino=phrase,cache_compatibles=len(yes),cache_no_coinciden=len(no),
            sin_detalle_sin_senal=len(unknown),ejemplo_cache=yes[0]["codigo"]))
    return sorted(suggestions,key=lambda x:(x["cache_no_coinciden"],-x["cache_compatibles"],-x["sin_detalle_sin_senal"],x["termino"]))[:10]

def analyze(rows,config,catalog,cut,*,demo=False,limited=False,start=None,version=None):
    base,variant,alternatives=create_profile(config,catalog,cut)
    results=[]; counts=Counter(); combinations=Counter()
    for row in rows:
        old=explain(base,row,cut)
        # Sólo se altera la capa de prioridad. El match final queda como autoridad del motor.
        new=explain(variant,row,cut) if alternatives else old
        if (old["estado"]=="coincidencia") != (new["estado"]=="coincidencia"):
            raise RuntimeError("Una señal experimental alteró el criterio final")
        counts[old["estado"]]+=1
        gained=old["estado"]=="sin_senal" and new["estado"]=="pendiente_detalle"
        rescued=old["estado"]=="coincidencia" and old["prioridad"]==0
        combinations["recuperadas"]+=int(gained); combinations["cache_sin_titulo"]+=int(rescued)
        words=palabras(row.get("titulo"))
        generic=bool(words & GENERICAS) and len(words)<=6
        sample_reason=("Nueva señal experimental en título" if gained else
            "Coincidencia verificada por ficha aunque el título no tenía señal" if rescued else
            "Título genérico; falta ficha" if old["estado"]=="sin_senal" and generic else
            "Muestra de control sin señal; falta ficha" if old["estado"]=="sin_senal" else None)
        results.append(dict(id=str(row["id"]),codigo=row["codigo"],titulo=row.get("titulo") or "",
            region=row.get("region_codigo"),monto=row.get("monto"),moneda=row.get("moneda"),
            organismo=row.get("organismo"),convocatoria=row.get("convocatoria"),reapertura_id=row.get("reapertura_id",0),
            antes=old,despues=new,recuperada=gained,cache_sin_titulo=rescued,auditoria=sample_reason,
            grupo_muestra="recuperada" if gained else "cache" if rescued else "generica" if generic else "control"))
    audit=[r for r in results if r["auditoria"]]
    # Muestra reproducible y estratificada; no extrapolar como tasa de falsos negativos.
    buckets={k:[] for k in ("recuperada","cache","generica","control")}
    for r in sorted(audit,key=lambda x:sha256((x["codigo"]+":"+str(x["convocatoria"])+":"+str(x["reapertura_id"])).encode()).hexdigest()):
        buckets[r["grupo_muestra"]].append(r)
    sample=[]
    while len(sample)<MAX_SAMPLE and any(buckets.values()):
        for b in buckets.values():
            if b and len(sample)<MAX_SAMPLE:sample.append(b.pop(0))
    keys=("coincidencia","pendiente_detalle","sin_senal","no_coincide","detalle_vacio","descartada")
    observed=Counter(r.get("region_codigo") for r in rows if type(r.get("region_codigo")) is int and 1<=r["region_codigo"]<=16)
    requested=base["regiones"] or list(range(1,17))
    return dict(demo=demo,parcial=limited,corte=cut.isoformat(),inicio=(start or cut).isoformat(),version=version,
        regiones_muestra=dict(observed),regiones_solicitadas=requested,regiones_sin_filas=[r for r in requested if r not in observed],
        total=len(rows),cache=sum(r.get("productos_solicitados") is not None for r in rows),
        conteos={k:counts[k] for k in keys},comparacion=dict(sin_senal_antes=counts["sin_senal"],
        sin_senal_despues=counts["sin_senal"]-combinations["recuperadas"],nuevas_priorizadas=combinations["recuperadas"],
        cache_sin_titulo=combinations["cache_sin_titulo"],coincidencias_antes=counts["coincidencia"],
        coincidencias_despues=counts["coincidencia"]),
        alternativas=alternatives,sugerencias=evidence_terms(results,base),auditoria_total=len(audit),muestra=sample,
        resultados=results)

def demo_rows(now):
    """Datos ficticios: incluye fichas con coincidencias fiables, sin señal y exclusiones."""
    data=[
        ("Pernos y tuercas",14,["Pernos hexagonales|31161601"],120000,1),
        ("Anclajes industriales",14,["Pernos hexagonales|31161601"],190000,1),
        ("Pernería y fijaciones",14,None,230000,1),
        ("Ferretería para mantención",14,None,450000,2),
        ("Anclajes industriales para montaje",14,None,150000,1),
        ("Adquisición de consumibles",14,None,340000,1),
        ("Servicio de reparación de techumbre",14,None,870000,1),
        ("Pernos usados",14,["Pernos usados|31161601"],88000,1),
        ("Pernos y fijaciones",13,["Pernos hexagonales|31161601"],230000,1),
        ("Insumos de ferretería",14,["Cinta adhesiva|31201501"],250000,1),
        ("Elementos para curaciones",14,["Gasas estériles|42311501"],150000,1),
        ("Guantes de látex",14,["Guantes de látex|42132203"],145000,2),
        ("Insumos para unidad clínica",14,None,99000,1),
        ("Material sanitario",14,None,200000,1),
        ("Equipos de oficina",13,["Computador portátil|43211503"],989000,1),
        ("Adquisición de equipamiento tecnológico",14,["Computador portátil|43211503"],950000,1),
        ("Computador y accesorios",14,None,870000,2),
        ("Suministros de informática",14,None,780000,1),
        ("Instrumentos y herramientas",10,None,100000,1),
        ("Suministros varios",14,[],120000,1),
        ("Material de fijación",14,None,320000,1),
        ("Insumos para obras menores",14,None,175000,2),
        ("Pernos para cierre vencido",14,["Pernos hexagonales|31161601"],50000,1)
    ]
    rows=[]
    for i,(title,region,items,amount,call) in enumerate(data,1):
        # La fuente conserva la hora de pared Chile etiquetada UTC; usar el mismo contrato que motor.
        close=(now+timedelta(hours=(-1 if i==len(data) else 8+i))).astimezone(CHILE).replace(tzinfo=timezone.utc)
        # Evitar cruces de catálogo ficticio: los productos reproducen los filtros declarados.
        rows.append(dict(id=i,codigo=f"DEMO-{i:03d}",titulo=title,region_codigo=region,
            fecha_cierre=close.isoformat(),elegible_alerta=True,convocatoria=str(call),reapertura_id=0,
            productos_solicitados=None if items is None else [dict(nombre_producto=x.split("|")[0],codigo_producto=x.split("|")[1]) for x in items],
            descripcion="",moneda="CLP",monto=amount,organismo="Organismo de demostración"))
    return rows

def fetch_snapshot(reader,url,key,cap=CAP,clock=None):
    """GET paginado por id, límite explícito, sin leer campos innecesarios."""
    clock=clock or (lambda:datetime.now(timezone.utc)); start=clock()
    rows=[]; last=0
    while len(rows)<cap:
        n=min(200,cap-len(rows))
        chunk=reader(url,key,"faro_candidatos",dict(select=COLUMNAS,id=f"gt.{last}",order="id.asc",limit=n))
        if not isinstance(chunk,list) or len(chunk)>n:raise RuntimeError("Página de candidatas inválida")
        for r in chunk:
            if type(r.get("id")) is not int or r["id"]<=last:raise RuntimeError("Paginación sin avance")
            last=r["id"];rows.append(r)
        if len(chunk)<n:return rows,False,start,clock()
    tail=reader(url,key,"faro_candidatos",dict(select="id",id=f"gt.{last}",order="id.asc",limit=1))
    if not isinstance(tail,list) or len(tail)>1:raise RuntimeError("Indicador de límite inválido")
    return rows,bool(tail),start,clock()

class Laboratory:
    def __init__(self,*,real,reader,url,key_provider,catalog_path=None,snapshot_provider=None):
        self.real=real;self.reader=reader;self.url=url;self.key_provider=key_provider;self.catalog_path=catalog_path
        self.snapshot_provider=snapshot_provider
        self._catalog=None;self._snapshot=None;self._loaded=0;self._lock=Lock()
    def catalog(self):
        with self._lock:
            if self._catalog is None:self._catalog=catalogo_local(self.catalog_path)
            return self._catalog
    def options(self):
        _,groups,version=self.catalog()
        return dict(grupos=groups,version=version,commit=CATALOGO_COMMIT,real=self.real)
    def run(self,config):
        catalog,_,version=self.catalog()
        create_profile(config,catalog,datetime.now(timezone.utc)) # Validar antes de leer radar.
        with self._lock:
            if self._snapshot is None or config.get("refresh") or monotonic()-self._loaded>300:
                if self.real:
                    self._snapshot=(self.snapshot_provider() if self.snapshot_provider is not None
                                    else fetch_snapshot(self.reader,self.url,self.key_provider()))
                else:
                    now=datetime.now(timezone.utc)
                    self._snapshot=demo_rows(now),False,now,now
                self._loaded=monotonic()
            rows,limited,start,cut=self._snapshot
        return analyze(rows,config,catalog,cut,demo=not self.real,limited=limited,start=start,version=version)
