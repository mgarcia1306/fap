"""Perfiles comerciales de public.clientes del proyecto Supabase FARO."""
import json
import hashlib
from functools import lru_cache
from urllib.request import urlopen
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


@lru_cache(maxsize=1)
def catalogo_faro():
    # Únicamente el catálogo estático de faro-web. Sin credenciales ni datos de clientes.
    url = ("https://raw.githubusercontent.com/mgarcia1306/faro-web/"
           "209990fa2d0fe90eafa2a8bf59cbe114c97743b4/data/rubros_faro.json")
    with urlopen(url,timeout=15) as response:
        datos = response.read(100000)
    if hashlib.sha256(datos).hexdigest() != "ef86a7be6d7b2c352148653e6c7011c55d215df2f8fcf36da8a5529dbea138c1":
        raise ValueError("Catálogo de FARO sin verificar")
    return {normalizar(nombre):set([c[:6] for c in r["categorias_onu"]]+r["productos_onu"])
            for grupo in json.loads(datos)["grupos"] for r in grupo["rubros"]
            for nombre in (r["id"],r["nombre"])}


def aplicar_catalogo(perfil):
    if perfil and perfil.get("rubros"):
        catalogo = catalogo_faro()
        perfil["categorias"] = set().union(*(catalogo.get(normalizar(r),set()) for r in perfil["rubros"]))
        perfil["categorias"].update(perfil["codigos_rubro"])
    return perfil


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
                codigos_producto=[v for v in productos if v in codigos],
                codigos_rubro=[v for v in rubros if v in codigos],excluir=fila.get("exclusiones") or [],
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
                perfiles.append(aplicar_catalogo(perfil))
        params["rut_empresa"] = "gt."+pagina[-1]["rut_empresa"]


def cargar_cobertura(consultar=pagina_clientes, ahora=None):
    """Cobertura de clientes activos y consentidos, independiente del horario.
    None significa nacional; conjunto vacío significa ausencia de cobertura.
    Los errores de lectura o datos inválidos nunca equivalen a cobertura vacía.
    """
    ahora = ahora or datetime.now(timezone.utc)
    params = dict(select="rut_empresa,cobertura_tipo,cobertura",
                  estado="ilike.activo", acepta_terminos="is.true",
                  acepta_alertas="is.true", order="rut_empresa.asc", limit=200,
                  fecha_inicio="lte."+ahora.isoformat())
    regiones = set()
    nacional = False
    while True:
        pagina = consultar(params.copy())
        if not isinstance(pagina, list):
            raise ValueError("Respuesta de cobertura inválida")
        if not pagina:
            return None if nacional else regiones
        for fila in pagina:
            tipo, cobertura = fila["cobertura_tipo"], fila["cobertura"]
            if tipo == "NACIONAL" and cobertura == []:
                nacional = True
            elif (tipo == "REGIONAL" and isinstance(cobertura, list)
                  and cobertura and all(type(r) is int and 1 <= r <= 16 for r in cobertura)):
                regiones.update(cobertura)
            else:
                raise ValueError("Cobertura de cliente inválida")
        ultimo = pagina[-1]["rut_empresa"]
        filtro = "gt."+ultimo
        if params.get("rut_empresa") == filtro:
            raise ValueError("Paginación de cobertura sin avance")
        params["rut_empresa"] = filtro
