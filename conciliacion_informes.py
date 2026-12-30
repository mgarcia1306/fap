"""Conciliación explícita; por defecto solo lectura, jamás reenvía SMTP."""
import argparse
from datetime import datetime,timezone
import json
import informes_faro
from monitor_supabase import Store

def leer_alertas(db,mensaje):
    filas=[]
    while True:
        p=db.request("faro_alertas",params=dict(mensaje_id="eq."+mensaje,
            select="cliente_id,oportunidad_id,convocatoria,reapertura_id,estado_entrega,mensaje_id,plan",
            order="cliente_id.asc,oportunidad_id.asc,convocatoria.asc,reapertura_id.asc",
            limit=200,offset=len(filas)))
        filas.extend(p)
        if len(p)<200: return filas

def clasificar(informe,filas):
    if not informe: return "sin_informe"
    if (len(filas)!=informe["cantidad"] or not filas or
        any(f["cliente_id"]!=informe["rut_cliente"] or f["mensaje_id"]!=informe["mensaje_id"]
            or f["plan"]!=informe["plan"] for f in filas)):
        return "lote_no_coincide"
    try:
        huella=informes_faro.clave_lote([dict(id=f["oportunidad_id"],convocatoria=f["convocatoria"],
                                             reapertura_id=f["reapertura_id"]) for f in filas])
    except (ValueError,KeyError,TypeError):
        return "lote_no_coincide"
    if huella!=informe["lote_sha256"]: return "lote_no_coincide"
    estados={f["estado_entrega"] for f in filas}
    if informe["estado"]=="reservado":
        return "reservado_sin_intento" if estados=={"preparada"} else "revisar_estado"
    if informe["estado"]=="incierto": return "incierto_no_reenviar"
    objetivo={"aceptado":"aceptada","fallido":"fallida"}.get(informe["estado"])
    if not objetivo: return "revisar_estado"
    if estados=={objetivo}: return "conciliado"
    if estados <= {"incierta",objetivo} and "incierta" in estados:
        return "reparar_"+objetivo
    return "revisar_estado"

def conciliar(db,mensaje,*,aplicar=False,consultar=informes_faro.consultar):
    informe=consultar(mensaje)
    filas=leer_alertas(db,mensaje)
    estado=clasificar(informe,filas)
    salida=dict(estado=estado,alertas=len(filas),actualizadas=0)
    if aplicar and estado in ("reparar_aceptada","reparar_fallida"):
        objetivo=estado.split("_",1)[1]
        # El reporte terminal debe seguir igual. No se reconstruye ni reenvía nada.
        if consultar(mensaje)!=informe:
            raise RuntimeError("Cambió el informe durante conciliación")
        n=sum(f["estado_entrega"]=="incierta" for f in filas)
        r=db.request("faro_alertas","PATCH",params=dict(cliente_id="eq."+informe["rut_cliente"],
            mensaje_id="eq."+mensaje,estado_entrega="eq.incierta",plan="eq."+informe["plan"]),
            data=dict(estado_entrega=objetivo,resultado_at=datetime.now(timezone.utc).isoformat()),
            prefer="return=representation")
        salida["actualizadas"]=len(r)
        salida["estado"]=clasificar(consultar(mensaje),leer_alertas(db,mensaje))
        if len(r)!=n or salida["estado"]!="conciliado":
            raise RuntimeError("Conciliación incompleta: repetir lectura, no reenviar")
    return salida

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mensaje",required=True,help="Message-ID exacto, no publicar en logs")
    p.add_argument("--aplicar",action="store_true",help="Sólo propaga resultado terminal comprobado")
    a=p.parse_args()
    print(json.dumps(conciliar(Store(),a.mensaje,aplicar=a.aplicar)))
