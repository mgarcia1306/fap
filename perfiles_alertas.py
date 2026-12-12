"""Perfiles comerciales de public.clientes del proyecto Supabase FARO."""
import json
import os
from http.client import HTTPSConnection
from urllib.parse import urlencode
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from matching_alertas import normalizar

CHILE = ZoneInfo("America/Santiago")
def proxima_entrega(plan, ahora):
    local = ahora.astimezone(CHILE)
    if plan == "premium":
        return local
    horas = {"prueba":[9], "pro":[9,17]}[plan]
    for dias in (0,1):
        for hora in horas:
            fecha = datetime.combine(local.date()+timedelta(days=dias),time(hora),CHILE)
            if fecha >= local:
                return fecha

HOST_CLIENTES = "hgffemxgrfpmavwrijwf.supabase.co"
URL_RADAR = "https://kqoxbbhazxlnqifzvfzh.supabase.co"
COLUMNAS = ("rut_empresa,estado,plan,fecha_inicio,fecha_fin,acepta_terminos,acepta_alertas,"
            "cobertura_tipo,cobertura,rubros_macro,productos_estrella,exclusiones,monto_min,monto_max")


def perfil_comercial(fila, ahora):
    if (normalizar(fila.get("estado")) != "activo" or fila.get("acepta_alertas") is not True
            or fila.get("acepta_terminos") is not True):
        return None
    inicio = fila.get("fecha_inicio")
    fin = fila.get("fecha_fin")
    if not inicio or datetime.fromisoformat(inicio.replace("Z","+00:00")) > ahora:
        return None
    vence = datetime.fromisoformat(fin.replace("Z","+00:00")) if fin else None
    if vence and vence <= ahora:
        return None
    plan = normalizar(fila.get("plan"))
    if plan in ("gratuito","prueba gratuita"):
        plan = "prueba"
    if plan not in ("prueba","pro","premium") or (plan=="prueba" and not vence):
        return None
    regiones = fila.get("cobertura")
    tipo = fila.get("cobertura_tipo")
    if tipo == "NACIONAL":
        if regiones != []:
            return None
    elif tipo == "REGIONAL":
        if not regiones or any(type(r) is not int or not 1<=r<=16 for r in regiones):
            return None
    else:
        return None
    rubros = [v.strip() for v in fila.get("rubros_macro") or [] if v and v.strip()]
    productos = [v.strip() for v in fila.get("productos_estrella") or [] if v and v.strip()]
    codigos = [v for v in rubros+productos if re.fullmatch(r"(?:[0-9]{2}){1,4}",v)]
    terminos = [v for v in productos if v not in codigos]
    if not (codigos or terminos):
        return None
    return dict(id=fila["rut_empresa"],activo=True,plan=plan,regiones=regiones,
                unspsc=codigos,terminos=terminos,rubros=[v for v in rubros if v not in codigos],
                codigos_producto=[v for v in productos if v in codigos],excluir=fila.get("exclusiones") or [],
                monto_min=fila.get("monto_min"),monto_max=fila.get("monto_max"),vence=vence)


def pagina_clientes(params):
    clave = os.environ.get("FARO_CLIENTES_SECRET_KEY")
    if not clave or clave == os.environ.get("SUPABASE_SECRET_KEY"):
        raise RuntimeError("Se requiere una credencial independiente de FARO para leer clientes")
    headers = {"apikey":clave,"Accept-Profile":"public","Accept":"application/json"}
    if not clave.startswith("sb_secret_"):
        headers["Authorization"] = "Bearer "+clave
    conn = HTTPSConnection(HOST_CLIENTES,timeout=30)
    try:
        conn.request("GET","/rest/v1/clientes?"+urlencode(params),headers=headers)
        respuesta = conn.getresponse()
        if respuesta.status != 200:
            raise RuntimeError(f"Lectura de FARO.public.clientes fallida (HTTP {respuesta.status})")
        return json.load(respuesta)
    finally:
        conn.close()


def cargar_perfiles(consultar=pagina_clientes, ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    params = dict(select=COLUMNAS,estado="ilike.activo",acepta_terminos="is.true",
                  acepta_alertas="is.true",order="rut_empresa.asc",limit=200,
                  fecha_inicio="lte."+ahora.isoformat(), **{"or":f"(fecha_fin.is.null,fecha_fin.gt.{ahora.isoformat()})"})
    perfiles = []
    while True:
        pagina = consultar(params.copy())
        if not pagina:
            return perfiles
        for fila in pagina:
            perfil = perfil_comercial(fila,ahora)
            if perfil:
                perfiles.append(perfil)
        params["rut_empresa"] = "gt."+pagina[-1]["rut_empresa"]
