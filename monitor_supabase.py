"""FARO: sincroniza publicaciones y cambios de Compra Ágil v2 hacia Supabase.
Solo usa librería estándar. No envía correos ni modifica state.json.
"""
import argparse
import hashlib
import json
import os
import random
import re
from chilecompra import consultar, obtener_json, etapa, metricas, registro, PausaAPI
from perfiles_alertas import cargar_cobertura, URL_RADAR
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

API_URL = "https://api2.mercadopublico.cl/v2/compra-agil"
SOURCE = "compra_agil_v2"
RECENT_CURSOR = "compra_agil_v2_reciente"
RECENT_LOOKBACK = timedelta(minutes=90)
REGIONAL = "faro_region_"
RETROSPECTIVA = timedelta(days=7)
OVERLAP = timedelta(minutes=20)
TRAMO_REANUDACION = timedelta(minutes=15)
WINDOW = timedelta(hours=1)
MAX_PAGES = 30
MIN_SPLIT_WINDOW = timedelta(minutes=2)
MAX_SPLIT_DEPTH = 7
MAX_ATTEMPTS = 4
MAX_CHUNKS_PER_RUN = 4
MAX_RUNTIME_SECONDS = 8 * 60
MIN_REMAINING_SECONDS = 60
CHILE_TZ = ZoneInfo("America/Santiago")


def horario_operativo(moment):
    """08:00–00:00 todos los días; 00:00–02:00 si el día anterior fue hábil.

    Por ejemplo, sábado 01:00 sigue siendo la ventana del viernes.
    No supone que el domingo carezca de publicaciones.
    """
    local = moment.astimezone(CHILE_TZ)
    if local.hour >= 8:
        return True
    if local.hour < 2:
        ayer = (local.date() - timedelta(days=1)).weekday()
        return ayer < 5
    return False


def api_wallclock_chile_as_utc(dt):
    """Compatibilidad API v2: interpreta filtros Z como hora de pared Chile.

    En la API real (2026-11-20) ventanas UTC genuinas retornan cero,
    mientras los mismos filtros con hora local Chile y sufijo Z retornan
    registros. Esta adaptación afecta SOLO las consultas del monitor
    reciente; el cursor persistido sigue usando UTC real.
    """
    local = dt.astimezone(CHILE_TZ)
    return local.replace(tzinfo=timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_dt(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def http_json(url, method="GET", headers=None, body=None):
    payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=payload, headers=headers or {}, method=method)
    # La confirmación perdida de un turno no debe producir otra reserva.
    intentos = 1 if url.endswith("/rpc/faro_api_tomar") else MAX_ATTEMPTS
    for attempt in range(intentos):
        try:
            with urlopen(request, timeout=35) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504, 522) or attempt == intentos - 1:
                raise RuntimeError(f"HTTP {exc.code} en Supabase") from None
            retry_after = exc.headers.get("Retry-After", "")
            delay = int(retry_after) if retry_after.isdigit() else 2 ** attempt * 5
        except (TimeoutError, URLError) as exc:
            if attempt == intentos - 1:
                raise RuntimeError("Agotados reintentos de conexión") from exc
            delay = 2 ** attempt * 5
        time.sleep(min(delay, 90) + random.random())
    raise RuntimeError("Error de conexión inesperado")


class Store:
    def __init__(self):
        self.url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1"
        self.key = os.environ["SUPABASE_SECRET_KEY"]
        self.headers = {"apikey": self.key, "Content-Type": "application/json"}
        # Las claves nuevas sb_secret_ no son JWT y no deben usarse como Bearer.
        if not self.key.startswith("sb_secret_"):
            self.headers["Authorization"] = "Bearer " + self.key

    def request(self, table, method="GET", params=None, data=None, prefer=None):
        url = self.url + "/" + table
        if params:
            url += "?" + urlencode(params, safe="(),.*")
        headers = dict(self.headers)
        if prefer:
            headers["Prefer"] = prefer
        return http_json(url, method, headers, data)

    def cursor(self, fuente=SOURCE):
        rows = self.request("sincronizaciones", params={
            "select": "ultimo_cambio_procesado_at",
            "fuente": "eq." + fuente,
            "limit": 1,
        })
        return parse_dt(rows[0]["ultimo_cambio_procesado_at"]) if rows and rows[0]["ultimo_cambio_procesado_at"] else None

    def upsert(self, table, records, conflict):
        if not records:
            return []
        return self.request(table, "POST", {"on_conflict": conflict}, records,
                            "resolution=merge-duplicates,return=representation")

    def save_cursor(self, dt, count, fuente=SOURCE):
        self.upsert("sincronizaciones", [{
            "fuente": fuente, "ultimo_cambio_procesado_at": iso(dt),
            "ultima_ejecucion_at": iso(datetime.now(timezone.utc)),
            "ultimo_exito_at": iso(datetime.now(timezone.utc)),
            "estado": "correcto", "registros_procesados": count,
            "ultimo_error": None, "actualizado_at": iso(datetime.now(timezone.utc)),
        }], "fuente")


class TooManyPagesError(RuntimeError):
    """La API anuncia más páginas de las que aceptamos por solicitud."""


def pagina_api(ticket, url, recurso):
    return consultar(Store(),recurso,lambda: obtener_json(url,ticket))


def _fetch_pages(ticket, since, until, filter_mode="cambios"):
    """Descarga todas las páginas de un subintervalo o falla sin datos parciales."""
    all_items = []
    if filter_mode == "cambios":
        period = {"cambio_desde": iso(since), "cambio_hasta": iso(until)}
        order = "FechaUltimaModificacion"
    elif filter_mode == "publicaciones":
        period = {"publicado_desde": iso(since), "publicado_hasta": iso(until)}
        order = "FechaPublicacion"
    else:
        raise ValueError(f"Filtro de consulta desconocido: {filter_mode}")
    params = {**period, "tamano_pagina": 50, "ordenar_por": order}
    for page in range(1, MAX_PAGES + 1):
        params["numero_pagina"] = page
        response = pagina_api(ticket, API_URL + "?" + urlencode(params), filter_mode)
        metricas["paginas"] += 1
        if not isinstance(response, dict) or response.get("success") != "OK":
            raise RuntimeError("Respuesta de ChileCompra inválida o sin éxito")
        payload = response.get("payload")
        if not isinstance(payload, dict):
            raise RuntimeError("Payload inválido")
        items, pagination = payload.get("items"), payload.get("paginacion")
        if not isinstance(items, list) or not isinstance(pagination, dict):
            raise RuntimeError("Estructura de paginación inesperada")
        pages = int(pagination["total_paginas"])
        if pages > MAX_PAGES:
            raise TooManyPagesError(f"ChileCompra anuncia {pages} páginas")
        all_items.extend(items)
        if page >= pages:
            return all_items
    raise RuntimeError("Paginación incompleta")


def fetch_changes(ticket, since, until, depth=0, filter_mode="cambios"):
    """Reduce intervalos saturados sin omitir páginas ni adelantar cursores.

    Ambos lados incluyen el punto medio para proteger eventos en el límite.
    Los resultados idénticos de esa frontera se deduplican por contenido.
    """
    try:
        if filter_mode == "cambios":
            return _fetch_pages(ticket, since, until)
        return _fetch_pages(ticket, since, until, filter_mode=filter_mode)
    except TooManyPagesError as exc:
        span = until - since
        if depth >= MAX_SPLIT_DEPTH or span <= MIN_SPLIT_WINDOW:
            raise RuntimeError(
                f"Intervalo {iso(since)} → {iso(until)} sigue saturado "
                f"tras {depth} divisiones; no se avanza cursor"
            ) from exc
        metricas["subdivisiones"] += 1
        midpoint = since + span / 2
        # Los parámetros API se serializan en segundos: evitamos mitades
        # que colapsen en la misma marca temporal.
        midpoint = midpoint.replace(microsecond=0)
        if midpoint <= since or midpoint >= until:
            raise RuntimeError("Intervalo demasiado pequeño para subdividir") from exc
        print(f"Intervalo saturado ({exc}). Dividiendo "
              f"{iso(since)} → {iso(midpoint)} → {iso(until)}",
              flush=True)
        left = fetch_changes(ticket, since, midpoint, depth + 1, filter_mode)
        right = fetch_changes(ticket, midpoint, until, depth + 1, filter_mode)
        merged = []
        seen = set()
        for item in left + right:
            fingerprint = json.dumps(item, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"))
            if fingerprint not in seen:
                seen.add(fingerprint)
                merged.append(item)
        return merged


def fetch_publications(ticket, since, until):
    """Consulta procesos por fecha de PUBLICACIÓN; no depende del último cambio."""
    return fetch_changes(ticket, since, until, filter_mode="publicaciones")


def api_publication_local(item):
    """Interpreta fechas de publicación como reloj de Chile según prueba v2.

    La API devuelve campos sin zona y, ocasionalmente, sufijo Z para
    horas que corresponden al reloj de Chile. No confiar en su offset.
    """
    fechas = item.get("fechas") or {}
    raw = fechas.get("fecha_publicacion")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Compra {item.get('codigo')} sin fecha de publicación")
    stamp = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    return stamp.replace(tzinfo=None).replace(tzinfo=CHILE_TZ)


def as_text(value):
    if isinstance(value, dict):
        return str(value.get("nombre") or value.get("descripcion") or value.get("codigo") or "")
    return str(value) if value is not None else None


def normalize(item):
    code = item.get("codigo")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Compra Ágil sin código")
    dates = item.get("fechas") or {}
    if not isinstance(dates, dict) or not dates.get("fecha_ultimo_cambio"):
        raise ValueError(f"Compra Ágil {code} sin fecha_ultimo_cambio")
    state = item.get("estado") or {}
    if not isinstance(state, dict):
        raise ValueError(f"Compra Ágil {code} con estado inválido")
    buyer = item.get("organismo") or item.get("comprador")
    amount = item.get("monto_disponible")
    if isinstance(amount, dict):
        amount = amount.get("valor")
    record = {
        "fuente": SOURCE, "codigo": code.strip(),
        "titulo": item.get("nombre"), "descripcion": item.get("descripcion"),
        "organismo": as_text(buyer),
        "estado_codigo": as_text(state.get("codigo")),
        "estado_nombre": as_text(state.get("glosa") or state.get("nombre") or state.get("descripcion")),
        "fecha_publicacion": dates.get("fecha_publicacion"),
        "fecha_cierre": dates.get("fecha_cierre"),
        "fecha_ultimo_cambio": dates["fecha_ultimo_cambio"],
        "datos_originales": item,
        "actualizada_at": iso(datetime.now(timezone.utc)),
    }
    if amount is not None and not isinstance(amount, (dict, list)):
        record["monto"] = amount
    signature = {key: record.get(key) for key in (
        "codigo", "titulo", "descripcion", "organismo", "estado_codigo",
        "fecha_publicacion", "fecha_cierre", "fecha_ultimo_cambio", "monto")}
    digest = hashlib.sha256(json.dumps(signature, sort_keys=True, ensure_ascii=False,
                                       default=str).encode("utf-8")).hexdigest()
    # Preserve the legacy fingerprint: normalization must not create history.
    institucion = item.get("institucion") or {}
    montos = item.get("montos") or {}
    record["organismo"] = institucion.get("organismo_comprador") or record.get("organismo")
    record["region_codigo"] = institucion.get("region")
    record["moneda"] = montos.get("moneda")
    if montos.get("monto_disponible") is not None:
        record["monto"] = montos["monto_disponible"]
    return record, digest


def fecha_chile(valor):
    return datetime.fromisoformat(valor.replace("Z","+00:00")).replace(tzinfo=CHILE_TZ)


def vigente(record, ahora):
    raw = record["datos_originales"]
    fechas = raw["fechas"]
    llamado = str((raw.get("convocatoria") or {}).get("estado_convocatoria"))
    if record["estado_codigo"] != "publicada" or llamado not in ("1","2") or fechas.get("fecha_cancelacion"):
        return False
    try:
        cierre = fecha_chile(record["fecha_cierre"])
        especifica = fechas.get("fecha_cierre_"+("primer" if llamado=="1" else "segundo")+"_llamado")
        return (api_publication_local(raw) <= ahora < cierre and
                (not especifica or fecha_chile(especifica).replace(second=0,microsecond=0)
                 == cierre.replace(second=0,microsecond=0)))
    except (AttributeError, TypeError, ValueError):
        return False


def firma_comercial(r):
    return (r["region_codigo"],r["fecha_cierre"],r["estado_codigo"],
            (r["datos_originales"].get("convocatoria") or {}).get("estado_convocatoria"))


def seleccionar_versiones_comerciales(items, regiones, existentes, ahora=None):
    """Selección previa a escritura; None representa cobertura nacional.

    Conserva la versión más reciente por código. Ante empate ambiguo,
    prefiere un estado no publicado para evitar alertas incorrectas.
    Las fichas existentes reciben actualizaciones aunque pierdan cobertura.
    """
    ahora = ahora or datetime.now(timezone.utc)
    ultimas = {}
    for item in items:
        record, digest = normalize(item)
        code = record["codigo"]
        anterior = ultimas.get(code)
        fecha = parse_dt(record["fecha_ultimo_cambio"])
        region = record["region_codigo"]
        if isinstance(region,str) and region.isdecimal():
            record["region_codigo"] = region = int(region)
        if type(region) is not int or not 1 <= region <= 16:
            if record["estado_codigo"] == "publicada":
                raise ValueError("Región compradora inválida")
        if record["estado_codigo"] == "publicada" and not vigente(record,ahora):
            record["estado_codigo"] = "en_revision"
        if anterior and fecha == anterior[0]:
            otro = anterior[1]
            if otro["estado_codigo"] != "publicada" and record["estado_codigo"] == "publicada":
                continue
            if otro["estado_codigo"] == record["estado_codigo"] == "publicada" and firma_comercial(otro)!=firma_comercial(record):
                record["estado_codigo"] = "en_revision"
        if anterior is None or fecha >= anterior[0]:
            ultimas[code] = (fecha, record, digest)
    seleccion = {}
    for code, (_, record, digest) in ultimas.items():
        region = record["region_codigo"]
        if code in existentes or (
            record["estado_codigo"] == "publicada"
            and (regiones is None or region in regiones)
        ):
            seleccion[code] = (record, digest)
    return seleccion


def guardar_versiones(db, items, regiones, ahora):
    codigos = sorted({item["codigo"] for item in items})
    existentes = set()
    for i in range(0,len(codigos),100):
        grupo = codigos[i:i+100]
        if any(not re.fullmatch(r"[A-Za-z0-9_-]+",c) for c in grupo):
            raise ValueError("Código de compra inválido")
        filas = db.request("oportunidades",params=dict(select="codigo",fuente="eq."+SOURCE,
                           codigo="in.("+",".join(grupo)+")"))
        existentes.update(f["codigo"] for f in filas)
    seleccion = seleccionar_versiones_comerciales(items, regiones, existentes, ahora)
    lote = [dict(registro=r,huella=h,alta=r["estado_codigo"]=="publicada" and
                 (regiones is None or r["region_codigo"] in regiones)) for r,h in seleccion.values()]
    escritos = 0
    for i in range(0,len(lote),50):
        parte = lote[i:i+50]
        n = db.request("rpc/faro_guardar_seleccion","POST",data={"p_lote":parte})
        if type(n) is not int or not 0<=n<=len(parte):
            raise RuntimeError("Lote sin confirmar")
        escritos += n
    print(f"Cobertura={sorted(regiones) if regiones is not None else 'nacional'} "
          f"observadas={len(codigos)} seleccionadas={len(lote)} escrituras={escritos}",flush=True)
    return escritos


def listar(ticket, desde, hasta):
    a,b = map(api_wallclock_chile_as_utc,(desde,hasta))
    with etapa("publicaciones"):
        publicaciones = fetch_publications(ticket,a,b)
    with etapa("cambios"):
        cambios = fetch_changes(ticket,a,b)
    return publicaciones+cambios


def synchronize_window(db,ticket,since,until):
    entradas = listar(ticket,since,until)
    ahora = datetime.now(timezone.utc)
    n = guardar_versiones(db,entradas,cargar_cobertura(ahora=ahora),ahora)
    db.save_cursor(until,n)
    return len(entradas),n


def territorios(db):
    return {int(f["fuente"][len(REGIONAL):]):f for f in db.request("sincronizaciones",params={
        "select":"fuente,ultimo_cambio_procesado_at,recuperar_hasta,estado",
        "fuente":"in.("+",".join(REGIONAL+str(i) for i in range(1,17))+")"})}


def preparar_regiones(db,regiones,ahora):
    activas = set(range(1,17)) if regiones is None else regiones
    anteriores = territorios(db)
    cambios = []
    previa = db.cursor(RECENT_CURSOR)
    if previa and previa > ahora:
        raise RuntimeError("Cursor reciente en el futuro")
    for region in sorted(activas | anteriores.keys()):
        fila = anteriores.get(region,{})
        meta = fila.get("recuperar_hasta")
        if region not in activas:
            if not meta:
                continue
            inicio,objetivo = None,None
        elif not meta:
            inicio,objetivo = iso(ahora-RETROSPECTIVA),iso(ahora)
        elif previa and previa < ahora-RECENT_LOOKBACK:
            # Cubrir también interrupciones entre ventanas del monitor.
            inicio = iso(min(previa,parse_dt(fila["ultimo_cambio_procesado_at"]))
                         if fila["estado"]!="correcto" else previa)
            objetivo = iso(ahora)
        else:
            continue
        cambios.append(dict(fuente=REGIONAL+str(region),estado="pendiente",
                       ultimo_cambio_procesado_at=inicio,recuperar_hasta=objetivo,
                       actualizado_at=iso(ahora),registros_procesados=0))
    if cambios:
        db.upsert("sincronizaciones",cambios,"fuente")


def recuperar_regiones(db,ticket,ahora,max_chunks=MAX_CHUNKS_PER_RUN):
    limite = time.monotonic()+MAX_RUNTIME_SECONDS
    regiones = cargar_cobertura(ahora=ahora)
    filas = territorios(db)
    pendientes = {r:f for r,f in filas.items() if f["recuperar_hasta"] and f["estado"]!="correcto"
                  and (regiones is None or r in regiones)}
    for _ in range(max_chunks):
        if not pendientes or time.monotonic()+MIN_REMAINING_SECONDS>=limite:
            break
        desde = min(parse_dt(f["ultimo_cambio_procesado_at"]) for f in pendientes.values())
        grupo = {r for r,f in pendientes.items() if parse_dt(f["ultimo_cambio_procesado_at"])==desde}
        hasta = min(desde+WINDOW,*(parse_dt(pendientes[r]["recuperar_hasta"]) for r in grupo))
        if hasta <= desde or hasta > ahora:
            raise RuntimeError("Límites de recuperación inválidos")
        entradas = listar(ticket,desde-timedelta(seconds=1),hasta)
        # Si cambia la región en la misma ventana, conservar también la versión
        # que salió del grupo para que una publicación anterior no cause un alta.
        zonas = {str(r) for r in grupo}
        codigos = {x["codigo"] for x in entradas
                   if str((x.get("institucion") or {}).get("region")) in zonas}
        items = [x for x in entradas if x["codigo"] in codigos]
        n = guardar_versiones(db,items,grupo,ahora)
        for r in sorted(grupo):
            f = pendientes[r]
            fin = hasta == parse_dt(f["recuperar_hasta"])
            marca = iso(datetime.now(timezone.utc))
            ok = db.request("sincronizaciones","PATCH",params={
                "fuente":"eq."+f["fuente"],"recuperar_hasta":"eq."+f["recuperar_hasta"],
                "ultimo_cambio_procesado_at":"eq."+f["ultimo_cambio_procesado_at"]},
                data=dict(ultimo_cambio_procesado_at=iso(hasta),estado="correcto" if fin else "pendiente",
                          registros_procesados=n,ultimo_exito_at=marca,ultima_ejecucion_at=marca,actualizado_at=marca),
                prefer="return=representation")
            if len(ok)!=1:
                raise RuntimeError("Cobertura modificada durante la recuperación")
            f["ultimo_cambio_procesado_at"]=iso(hasta)
            if fin:
                pendientes.pop(r)
        print(f"Regiones {sorted(grupo)} confirmadas hasta {iso(hasta)}",flush=True)
    print("Recuperaciones pendientes",sorted(pendientes),flush=True)
    return len(pendientes)


def recover_backlog(db, ticket, now, max_chunks=MAX_CHUNKS_PER_RUN,
                    deadline=None):
    """Procesa tramos consecutivos sin saltarse ni adelantar el cursor.

    El avance se confirma en Supabase dentro de synchronize_window, solo
    después de guardar todas las oportunidades y sus cambios.
    """
    cursor = db.cursor() or now - WINDOW
    if cursor > now:
        raise RuntimeError("Cursor de sincronización está en el futuro")
    processed = 0
    total_records = 0

    while cursor < now and processed < max_chunks:
        if deadline is not None and time.monotonic() + MIN_REMAINING_SECONDS >= deadline:
            print("Presupuesto de tiempo agotado: continuaremos en la siguiente ejecución.",
                  flush=True)
            break
        until = min(cursor + WINDOW, now)
        since = cursor - OVERLAP
        print(f"Tramo {processed + 1}/{max_chunks}: {iso(since)} → {iso(until)}",
              flush=True)
        total, unique = synchronize_window(db, ticket, since, until)
        cursor = until
        processed += 1
        total_records += total
        print(f"OK tramo: entradas={total}, códigos únicos={unique}, cursor={iso(cursor)}",
              flush=True)

    pending = max(timedelta(0), now - cursor)
    print(f"Resumen: tramos={processed}, registros={total_records}, "
          f"pendiente_horas={pending.total_seconds()/3600:.2f}",
          flush=True)
    if pending:
        print("Quedan intervalos pendientes; se recuperarán en próximas ejecuciones.",
              flush=True)
    else:
        print("Sincronización al día al inicio de esta ejecución.", flush=True)
    return processed, cursor


def monitor_actualidad(db,ticket,now):
    regiones = cargar_cobertura(ahora=now)
    previo = db.cursor(RECENT_CURSOR)
    if previo and previo>now:
        raise RuntimeError("Cursor reciente en el futuro")
    desde = now - RECENT_LOOKBACK
    if previo and previo.astimezone(CHILE_TZ).utcoffset()==now.astimezone(CHILE_TZ).utcoffset():
        desde = max(desde,previo-OVERLAP)
    if api_wallclock_chile_as_utc(desde)>=api_wallclock_chile_as_utc(now):
        desde = now-RECENT_LOOKBACK
    registro("ventana",desde=iso(desde),hasta=iso(now),minutos=round((now-desde).total_seconds()/60,2))
    # Tras otra ejecución perdida, confirmar tramos completos sin repetir el
    # solapamiento de 20 minutos dentro del mismo trabajo. Nunca retroceder.
    dividir = (previo is not None and now-previo>OVERLAP and
               desde.astimezone(CHILE_TZ).utcoffset()==now.astimezone(CHILE_TZ).utcoffset())
    hasta = min(now,max(previo+timedelta(minutes=5),desde+TRAMO_REANUDACION)) if dividir else now
    escritos = 0
    primera = True
    while True:
        # Absorber el resto del reloj del runner sin abrir otro par de listados.
        if now-hasta < MIN_SPLIT_WINDOW:
            hasta = now
        items = listar(ticket,desde,hasta)
        with etapa("persistencia"):
            n = guardar_versiones(db,items,regiones,now)
            if primera:
                # Registrar brechas y nuevas regiones antes de mover el cursor.
                preparar_regiones(db,regiones,now)
                primera = False
            db.save_cursor(hasta,n,fuente=RECENT_CURSOR)
            escritos += n
        registro("tramo_confirmado",hasta=iso(hasta),escrituras=n)
        if hasta==now:
            return escritos
        desde,hasta = hasta-timedelta(seconds=1),min(now,hasta+TRAMO_REANUDACION)


def main():
    parser = argparse.ArgumentParser(description="FARO Compra Ágil → Supabase")
    parser.add_argument("--modo", choices=("historico", "actualidad", "regiones"),
                        default="historico")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and not horario_operativo(now):
        print("Fuera de horario FARO (America/Santiago). Sin consultas.", flush=True)
        return
    ticket = os.environ["CHILECOMPRA_TICKET"]
    if os.environ.get("SUPABASE_URL","").rstrip("/") != URL_RADAR:
        raise RuntimeError("Proyecto de radar incorrecto")
    db = Store()
    if db.request("rpc/faro_margen_ingesta", "POST", data={}) is not True:
        raise RuntimeError("FARO pausado por espacio. No se consultó la API ni se avanzó el cursor.")
    completo = False
    try:
        with etapa(args.modo):
            if args.modo == "actualidad":
                monitor_actualidad(db, ticket, now)
            elif args.modo == "regiones":
                recuperar_regiones(db,ticket,now)
            else:
                deadline = time.monotonic() + MAX_RUNTIME_SECONDS
                recover_backlog(db, ticket, now, deadline=deadline)
        completo = True
    except PausaAPI:
        print("Ventana aplazada. Se conserva el último cursor confirmado.", flush=True)
    if args.modo=="actualidad" and os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as salida:
            print("confirmada="+str(completo).lower(),file=salida)


if __name__ == "__main__":
    main()
