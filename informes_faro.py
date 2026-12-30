"""Registro comercial en FARO, independiente del radar. No transmite correos."""
import hashlib
import json
import os
import secrets
from http.client import HTTPSConnection
from urllib.parse import urlencode
from perfiles_alertas import HOST_CLIENTES

def clave_lote(filas):
    claves=sorted((int(f["id"]),int(f["convocatoria"]),int(f.get("reapertura_id",0))) for f in filas)
    if not claves or len(claves)!=len(set(claves)):
        raise ValueError("Lote vacío o duplicado")
    return hashlib.sha256(json.dumps(claves,separators=(",",":")).encode()).hexdigest()

def _request(path,metodo,datos=None):
    clave=os.environ.get("FARO_CLIENTES_SECRET_KEY")
    if not clave or clave==os.getenv("SUPABASE_SECRET_KEY"):
        raise RuntimeError("Credencial FARO independiente requerida")
    headers={"apikey":clave,"Content-Type":"application/json","Accept":"application/json"}
    if not clave.startswith("sb_secret_"):
        headers["Authorization"]="Bearer "+clave
    conn=HTTPSConnection(HOST_CLIENTES,timeout=30)
    try:
        conn.request(metodo,"/rest/v1/"+path,body=json.dumps(datos) if datos is not None else None,headers=headers)
        r=conn.getresponse()
        if r.status!=200:
            raise RuntimeError(f"Registro de informe HTTP {r.status}")
        return json.load(r)
    finally:
        conn.close()

def rpc(nombre,datos):
    if nombre not in ("faro_informe_reservar","faro_informe_iniciar","faro_informe_finalizar","faro_informe_token_reservar"):
        raise ValueError("RPC no autorizada")
    return _request("rpc/"+nombre,"POST",datos)

def consultar(mensaje):
    filas=_request("faro_informes?"+urlencode(dict(
        select="mensaje_id,rut_cliente,numero,lote_sha256,cantidad,plan,estado,aceptado_at",
        mensaje_id="eq."+mensaje,limit=2)),"GET")
    if not isinstance(filas,list) or len(filas)>1:
        raise RuntimeError("Identidad de informe ambigua")
    return filas[0] if filas else None

def reservar(perfil,mensaje,filas):
    r=rpc("faro_informe_reservar",dict(p_cliente=perfil["id"],p_mensaje=mensaje,
          p_lote=clave_lote(filas),p_cantidad=len(filas),p_plan=perfil["plan"]))
    if (not isinstance(r,dict) or r.get("mensaje_id")!=mensaje or
            r.get("estado")!="reservado" or type(r.get("numero")) is not int or r["numero"]<1):
        raise RuntimeError("Reserva de informe no confirmada")
    return r["numero"]

def iniciar(mensaje,intento):
    return rpc("faro_informe_iniciar",dict(p_mensaje=mensaje,p_intento=intento)) is True

def finalizar(mensaje,intento,estado):
    if rpc("faro_informe_finalizar",dict(p_mensaje=mensaje,p_intento=intento,p_estado=estado)) is not True:
        raise RuntimeError("Resultado de informe no confirmado")


def reservar_token_valoracion(mensaje):
    """Solo devolver el token si su hash quedó reservado para este informe."""
    token = secrets.token_urlsafe(32)
    resumen = hashlib.sha256(token.encode("ascii")).hexdigest()
    if rpc("faro_informe_token_reservar",dict(p_mensaje=mensaje,p_hash=resumen)) is not True:
        raise RuntimeError("Reserva de valoración no confirmada")
    return token
