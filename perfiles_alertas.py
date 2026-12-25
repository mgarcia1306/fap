"""Perfiles comerciales de public.clientes del proyecto Supabase FARO."""
import json
import hashlib
from functools import lru_cache
from pathlib import Path
import os
from http.client import HTTPSConnection
from urllib.parse import urlencode
import re
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from matching_alertas import normalizar

CHILE = ZoneInfo("America/Santiago")

def horas_validas(valores):
    if not isinstance(valores,list) or not valores:
        raise ValueError("Horario vacío o inválido en FARO")
    horas = tuple(sorted(time.fromisoformat(v) for v in valores))
    if len(set(horas))!=len(horas) or any(t.tzinfo or t.second or t.microsecond for t in horas):
        raise ValueError("Cada horario debe indicar un minuto local único")
    return horas


def cargar_planes():
    filas = pagina_clientes(dict(select="codigo,inmediato,horarios_entrega"), tabla="planes")
    planes = {}
    for fila in filas:
        codigo = fila["codigo"]
        if codigo not in ("gratuito","pro","premium"):
            continue
        plan = "prueba" if codigo=="gratuito" else codigo
        inmediato = fila["inmediato"]
        horarios = fila["horarios_entrega"]
        if plan in planes or type(inmediato) is not bool or inmediato != (horarios is None):
            raise ValueError("Configuración de plan ambigua")
        planes[plan] = None if inmediato else horas_validas(horarios)
    if not planes:
        raise ValueError("No se recibieron planes de FARO")
    return planes


def proxima_entrega(perfil, ahora):
    if ahora.tzinfo is None:
        raise ValueError("La fecha de cálculo requiere zona horaria")
    local = ahora.astimezone(CHILE)
    horas = perfil["horarios"]
    if horas is None:
        return local
    for dias in (0,1):
        for hora in horas:
            fecha = datetime.combine(local.date()+timedelta(days=dias),hora,CHILE)
            # Comparar instantes reales al repetirse una hora en otoño.
            utc = fecha.astimezone(timezone.utc)
            if utc >= ahora.astimezone(timezone.utc):
                return utc.astimezone(CHILE)
    raise ValueError("No se encontró turno diario")

HOST_CLIENTES = "hgffemxgrfpmavwrijwf.supabase.co"
URL_RADAR = "https://kqoxbbhazxlnqifzvfzh.supabase.co"
COLUMNAS = ("rut_empresa,estado,plan,fecha_inicio,fecha_fin,acepta_terminos,acepta_alertas,"
            "cobertura_tipo,cobertura,rubros_macro,productos_estrella,exclusiones,monto_min,monto_max,horarios_entrega")


class CatalogoFaro(dict):
    """Mapa de códigos compatible con v3; señales adicionales separadas."""
    def __init__(self):
        super().__init__()
        self.senales = {}


def construir_catalogo(datos):
    catalogo = CatalogoFaro()
    for grupo in json.loads(datos)["grupos"]:
        for rubro in grupo["rubros"]:
            codigos = set([c[:6] for c in rubro["categorias_onu"]] + rubro["productos_onu"])
            terminos = tuple(dict.fromkeys(rubro.get("equivalencias", []) + rubro.get("senales_busqueda", [])))
            for nombre in (rubro["id"], rubro["nombre"]):
                clave = normalizar(nombre)
                if clave in catalogo and catalogo[clave] != codigos:
                    raise ValueError("Rubro ambiguo en catálogo FARO")
                catalogo[clave] = codigos
                catalogo.senales[clave] = terminos
    return catalogo


# Copia exacta de faro-web:data/rubros_faro.json en el commit fijado.
# Actualizar el archivo, el commit y el SHA-256 conjuntamente.
CATALOGO_COMMIT = "fc534cb22b98f43ee00de9537b2c63d9da320fbc"
CATALOGO_SHA256 = "aa25c2d7e4b95650416807ece5c988a3292655918736565ec12ef9e9cf05bee2"
CATALOGO_LOCAL = Path(__file__).resolve().with_name("rubros_faro_v4.json")


@lru_cache(maxsize=1)
def catalogo_faro():
    """Carga la copia local verificada, sin depender de servicios externos."""
    try:
        with CATALOGO_LOCAL.open("rb") as archivo:
            datos = archivo.read(100001)
    except OSError as exc:
        raise ValueError("No se pudo leer el catálogo local de FARO") from exc
    if len(datos) > 100000 or hashlib.sha256(datos).hexdigest() != CATALOGO_SHA256:
        raise ValueError("Catálogo local de FARO sin verificar")
    return construir_catalogo(datos)


def aplicar_catalogo(perfil, catalogo=None):
    if perfil and perfil.get("rubros"):
        catalogo = catalogo_faro() if catalogo is None else catalogo
        perfil["categorias"] = set().union(*(catalogo.get(normalizar(r),set()) for r in perfil["rubros"]))
        perfil["categorias"].update(perfil["codigos_rubro"])
        senales = getattr(catalogo, "senales", {})
        perfil["senales_rubro"] = tuple(dict.fromkeys(
            t for r in perfil["rubros"] for t in senales.get(normalizar(r), ())))
    return perfil


def perfil_comercial(fila, ahora, planes):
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
    base = planes[plan]
    personalizada = fila["horarios_entrega"]
    horarios = base if personalizada is None else horas_validas(personalizada)
    return dict(id=fila["rut_empresa"],activo=True,plan=plan,regiones=regiones,horarios=horarios,
                unspsc=codigos,terminos=terminos,rubros=[v for v in rubros if v not in codigos],
                codigos_producto=[v for v in productos if v in codigos],
                codigos_rubro=[v for v in rubros if v in codigos],excluir=fila.get("exclusiones") or [],
                monto_min=fila.get("monto_min"),monto_max=fila.get("monto_max"),vence=vence)


def pagina_clientes(params, *, tabla="clientes"):
    if tabla not in ("clientes","planes"):
        raise ValueError("Tabla de FARO no permitida")
    clave = os.environ.get("FARO_CLIENTES_SECRET_KEY")
    if not clave or clave == os.environ.get("SUPABASE_SECRET_KEY"):
        raise RuntimeError("Se requiere una credencial independiente de FARO para leer clientes")
    headers = {"apikey":clave,"Accept-Profile":"public","Accept":"application/json"}
    if not clave.startswith("sb_secret_"):
        headers["Authorization"] = "Bearer "+clave
    conn = HTTPSConnection(HOST_CLIENTES,timeout=30)
    try:
        conn.request("GET",f"/rest/v1/{tabla}?"+urlencode(params),headers=headers)
        respuesta = conn.getresponse()
        if respuesta.status != 200:
            raise RuntimeError(f"Lectura de FARO.public.{tabla} fallida (HTTP {respuesta.status})")
        return json.load(respuesta)
    finally:
        conn.close()


def cargar_perfiles(consultar=pagina_clientes, ahora=None, planes=None):
    if planes is None:
        planes = cargar_planes()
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
            perfil = perfil_comercial(fila,ahora,planes)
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
