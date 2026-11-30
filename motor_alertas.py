"""Motor FARO independiente. Simulación por defecto; sin envío de alertas."""
import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import quote
from monitor_supabase import Store, API_URL, SOURCE, parse_dt

PRIORIDAD = re.compile(r"ferreter|construcci[oó]n|cemento|madera|pintura|tornillo|gasfiter|materiales|fijaci[oó]n", re.I)

def huella(raw):
    return hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

def detalle_minimo(response, codigo):
    p = response.get("payload")
    if response.get("success") != "OK" or not isinstance(p, dict) or p.get("codigo") != codigo:
        raise ValueError("Detalle inválido")
    productos = p.get("productos_solicitados")
    if not isinstance(productos, list) or any(not isinstance(x, dict) for x in productos):
        raise ValueError("Productos inválidos")
    entrega = p.get("entrega") or {}
    return dict(descripcion=p.get("descripcion"), productos_solicitados=[
        {k:v for k,v in x.items() if k in ("codigo_producto","nombre_producto","nombre","descripcion","cantidad","unidad","unidad_medida","especificaciones")} for x in productos],
        direccion_entrega=entrega.get("direccion_entrega"), plazo_entrega_dias=entrega.get("plazo_entrega_dias"),
        id_orden_compra=p.get("id_orden_compra"), documentos=[
        {k:v for k,v in x.items() if k in ("id","nombre")} for x in (p.get("documentos") or [])])

def fetch_detail(ticket, codigo):
    # Una solicitud por intento; sin reintentos automáticos.
    req = Request(API_URL + "/" + quote(codigo, safe=""), headers={"ticket":ticket,"Accept":"application/json"})
    with urlopen(req, timeout=35) as response:
        return json.load(response)

def candidatos(db, region):
    rows = []
    offset = 0
    while True:
        page = db.request("oportunidades_clasificadas", params={"select":"id,codigo,titulo,fecha_cierre","elegible_alerta":"eq.true","region_codigo":"eq."+str(region),"order":"id.asc","limit":200,"offset":offset})
        rows.extend(page)
        if len(page)<200:
            break
        offset += len(page)
    return sorted(rows, key=lambda r:(not bool(PRIORIDAD.search(r.get("titulo") or "")),r["fecha_cierre"],r["id"]))

def run(db, region=14, limite=5, ejecutar=False, ticket=None, fetch=fetch_detail):
    if not 0 <= limite <= 5:
        raise ValueError("Límite piloto: 0 a 5")
    if ejecutar and not ticket:
        raise ValueError("Falta ticket")
    result = {"candidatos":0,"cache":0,"pendientes":0,"consultas":0,"guardados":0,"errores":0}
    for row in candidatos(db,region):
        result["candidatos"] += 1
        source = db.request("oportunidades",params={"select":"datos_originales,fecha_ultimo_cambio","id":"eq."+str(row["id"]),"fuente":"eq."+SOURCE})
        if not source:
            continue
        raw = source[0]
        digest = huella(raw["datos_originales"])
        cache = db.request("oportunidades_detalle",params={"select":"huella_fuente,fecha_cambio_fuente","oportunidad_id":"eq."+str(row["id"])})
        if cache and cache[0]["huella_fuente"] == digest and parse_dt(cache[0]["fecha_cambio_fuente"]) == parse_dt(raw["fecha_ultimo_cambio"]):
            result["cache"] += 1
            continue
        result["pendientes"] += 1
        if not ejecutar or result["consultas"] >= limite:
            continue
        # Revalidar elegibilidad antes de gastar una solicitud.
        if not db.request("oportunidades_clasificadas",params={"select":"id","id":"eq."+str(row["id"]),"elegible_alerta":"eq.true"}):
            continue
        result["consultas"] += 1
        try:
            detail = detalle_minimo(fetch(ticket,row["codigo"]),row["codigo"])
            current = db.request("oportunidades",params={"select":"datos_originales,fecha_ultimo_cambio","id":"eq."+str(row["id"])})
            if not current or huella(current[0]["datos_originales"]) != digest:
                continue
            db.upsert("oportunidades_detalle",[dict(detail,oportunidad_id=row["id"],huella_fuente=digest,fecha_cambio_fuente=raw["fecha_ultimo_cambio"],fecha_consulta=datetime.now(timezone.utc).isoformat())],"oportunidad_id")
            result["guardados"] += 1
        except Exception:
            result["errores"] += 1
            break
    return result

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--region",type=int,default=14)
    p.add_argument("--limite",type=int,default=5)
    p.add_argument("--enriquecer",action="store_true")
    a = p.parse_args()
    print(json.dumps(run(Store(),a.region,a.limite,a.enriquecer,os.getenv("CHILECOMPRA_TICKET"))))

if __name__ == "__main__":
    main()
