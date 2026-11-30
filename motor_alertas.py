"""Motor FARO independiente. Simulación por defecto; sin envío de alertas."""
import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import quote
from monitor_supabase import Store, API_URL, parse_dt
from matching_alertas import evaluar, clave_alerta
from perfiles_alertas import cargar_perfiles, proxima_entrega, perfiles_desde_sheets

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
    ultimo = 0
    while True:
        params = {"select":"*", "id":f"gt.{ultimo}", "order":"id.asc", "limit":200}
        if region is not None:
            params["region_codigo"] = f"eq.{region}"
        page = db.request("faro_candidatos", params=params)
        rows.extend(page)
        if len(page) < 200:
            break
        ultimo = page[-1]["id"]
    return sorted(rows, key=lambda r:(not bool(PRIORIDAD.search(r.get("titulo") or "")),r["fecha_cierre"],r["id"]))

def run(db, region=14, limite=5, ejecutar=False, ticket=None, fetch=fetch_detail,
        perfiles=None, persistir=False, ahora=None):
    if not 0 <= limite <= 5:
        raise ValueError("Límite piloto: 0 a 5")
    if ejecutar and not ticket:
        raise ValueError("Falta ticket")
    ahora = ahora or datetime.now(timezone.utc)
    result = dict.fromkeys(("candidatos","cache","pendientes","consultas","guardados","errores",
                            "coincidencias","encoladas"), 0)
    presupuesto_agotado = False
    for row in candidatos(db,region):
        compatibles = [p for p in (perfiles or []) if p["activo"] and
                       (not p["regiones"] or row["region_codigo"] in p["regiones"])]
        if perfiles is not None and not compatibles:
            continue
        result["candidatos"] += 1
        detail = row
        if row["productos_solicitados"] is None:
            result["pendientes"] += 1
            if not ejecutar or presupuesto_agotado or result["consultas"] >= limite:
                continue
            args = {"p_id":row["id"], "p_version":row["version"]}
            if not db.request("rpc/faro_reservar","POST",data=args):
                presupuesto_agotado = db.request("faro_cupos_detalle")[0]["libres"] == 0
                continue
            result["consultas"] += 1
            try:
                detail = detalle_minimo(fetch(ticket,row["codigo"]),row["codigo"])
            except Exception as exc:
                result["tipo_error"] = type(exc).__name__
                if getattr(exc,"code",None):
                    result["estado_http"] = exc.code
                result["errores"] += 1
                presupuesto_agotado = True
                continue
            if not db.request("rpc/faro_guardar_detalle","POST",data=dict(args,
                    p_cambio=row["fecha_ultimo_cambio"],p_detalle=detail)):
                continue
            result["guardados"] += 1
        else:
            result["cache"] += 1
        if row["convocatoria"] not in ("1","2"):
            continue
        for perfil in compatibles:
            if not evaluar(perfil,row,detail):
                continue
            cliente, oid, llamado = clave_alerta(perfil["id"],row["id"],int(row["convocatoria"]))
            disponible = proxima_entrega(perfil["plan"],ahora)
            if disponible >= parse_dt(row["fecha_cierre"]):
                continue
            result["coincidencias"] += 1
            if persistir:
                creada = db.request("rpc/faro_encolar","POST",data={
                    "p_cliente":cliente,"p_id":oid,"p_llamado":llamado,"p_version":row["version"],
                    "p_plan":perfil["plan"],"p_fecha":disponible.isoformat()})
                result["encoladas"] += int(creada)
    return result

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--region",type=int,default=14)
    p.add_argument("--limite",type=int,default=5)
    p.add_argument("--enriquecer",action="store_true")
    p.add_argument("--perfiles",help="Exportación CSV privada de CLIENTES")
    p.add_argument("--encolar",action="store_true")
    p.add_argument("--sheets",action="store_true",help="Leer CLIENTES con OAuth de solo lectura")
    p.add_argument("--borradores",help="Directorio privado para correos .eml disponibles")
    p.add_argument("--plantilla",help="Ruta a correo_oportunidades.html")
    a = p.parse_args()
    if a.sheets and a.perfiles:
        p.error("Elige una fuente de perfiles")
    if a.borradores and not (a.sheets or a.perfiles):
        p.error("Los borradores requieren perfiles")
    if a.encolar and not (a.perfiles or a.sheets):
        p.error("--encolar requiere --perfiles")
    perfiles = cargar_perfiles(a.perfiles) if a.perfiles else perfiles_desde_sheets() if a.sheets else None
    resultado = run(Store(),a.region,a.limite,a.enriquecer,os.getenv("CHILECOMPRA_TICKET"),
                    perfiles=perfiles,persistir=a.encolar)
    if a.borradores:
        from reporte_alertas import preparar_pendientes
        resultado["borradores"] = preparar_pendientes(Store(),perfiles,a.borradores,
                datetime.now(timezone.utc),a.plantilla,a.region)
    print(json.dumps(resultado))
    if resultado["errores"]:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
