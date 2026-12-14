"""FARO: sincroniza publicaciones y cambios de Compra Ágil v2 hacia Supabase.
Solo usa librería estándar. No envía correos ni modifica state.json.
"""
import argparse
import hashlib
import json
import os
import random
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
# Cohorte permanente: compras publicadas desde la hora de inicio en Chile.
PILOT_START = datetime(2026, 11, 20, 18, 51, tzinfo=ZoneInfo("America/Santiago"))
OVERLAP = timedelta(minutes=20)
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
    for attempt in range(MAX_ATTEMPTS):
        try:
            with urlopen(request, timeout=35) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504, 522) or attempt == MAX_ATTEMPTS - 1:
                detail = exc.read(250).decode("utf-8", errors="replace")
                raise RuntimeError(f"HTTP {exc.code} en {url.split('?')[0]}: {detail}") from exc
            retry_after = exc.headers.get("Retry-After", "")
            delay = int(retry_after) if retry_after.isdigit() else 2 ** attempt * 5
        except (TimeoutError, URLError) as exc:
            if attempt == MAX_ATTEMPTS - 1:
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
        response = http_json(API_URL + "?" + urlencode(params),
                             headers={"ticket": ticket, "Accept": "application/json"})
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


def pertenece_piloto(item):
    publicada = api_publication_local(item)
    return publicada >= PILOT_START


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


def guardar_oportunidad(db, code, record, digest):
    """Persiste una compra; conserva el código en el error para diagnosticar fallos.

    La RPC hace upsert por (fuente, codigo) y deduplica cambios por huella,
    de modo que reintentar una solicitud con respuesta perdida es seguro.
    """
    try:
        result = db.request("rpc/faro_guardar_oportunidad", method="POST",
                            data={"p_registro": record, "p_huella": digest})
    except Exception as exc:
        raise RuntimeError(f"Fallo guardando oportunidad {code}: {exc}") from exc
    if not isinstance(result, int) or result <= 0:
        raise RuntimeError(f"No se confirmó el guardado de {code}")


def seleccionar_versiones_comerciales(items, regiones, existentes):
    """Selección previa a escritura; None representa cobertura nacional.

    Conserva la versión más reciente por código. Ante empate ambiguo,
    prefiere un estado no publicado para evitar alertas incorrectas.
    Las fichas existentes reciben actualizaciones aunque pierdan cobertura.
    """
    ultimas = {}
    for item in items:
        record, digest = normalize(item)
        code = record["codigo"]
        anterior = ultimas.get(code)
        fecha = parse_dt(record["fecha_ultimo_cambio"])
        prioridad = (fecha, record["estado_codigo"] != "publicada")
        if anterior is None or prioridad >= anterior[0]:
            ultimas[code] = (prioridad, record, digest)
    seleccion = {}
    for code, (_, record, digest) in ultimas.items():
        region = record["region_codigo"]
        if code in existentes or (
            record["estado_codigo"] == "publicada"
            and (regiones is None or region in regiones)
        ):
            seleccion[code] = (record, digest)
    return seleccion


def guardar_versiones(db, items):
    """Conserva cada versión observada y devuelve la última por código para el resumen."""
    por_codigo = {}
    for item in items:
        record, digest = normalize(item)
        versiones = por_codigo.setdefault(record["codigo"], {})
        # La huella antigua cubre solo algunos campos. Una oferta o un llamado
        # pueden cambiar sin alterar esa huella ni la hora informada.
        contenido = json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        versiones.setdefault(contenido, (record, digest))
    ultimas = {}
    for code, versiones in por_codigo.items():
        ordenadas = sorted(versiones.values(), key=lambda v: parse_dt(v[0]["fecha_ultimo_cambio"]))
        for record, digest in ordenadas:
            guardar_oportunidad(db, code, record, digest)
        ultimas[code] = ordenadas[-1][0]
    return ultimas


def synchronize_window(db, ticket, since, until):
    entries = fetch_changes(ticket, since, until)
    unique = guardar_versiones(db, entries)
    db.save_cursor(until, len(unique))
    return len(entries), len(unique)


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


def monitor_actualidad(db, ticket, now):
    """Consulta tanto publicaciones recientes como modificaciones recientes.

    Ambos listados se unen por código y contenido y conservan las versiones observadas.
    El cursor reciente solo avanza tras completar ambas consultas y la escritura.
    """
    if now < PILOT_START.astimezone(timezone.utc):
        print("Piloto FARO: aún no comienza; sin consultas.", flush=True)
        return 0
    desde = max(now - RECENT_LOOKBACK, PILOT_START.astimezone(timezone.utc))
    hasta = now
    print(f"FARO piloto continuo: {iso(desde)} → {iso(hasta)}", flush=True)
    # Consultas independientes: un proceso nuevo no siempre figura en
    # una búsqueda exclusivamente basada en fecha de última modificación.
    # La API v2 interpreta 'Z' como hora de pared Chile en los filtros.
    # No modificar 'desde'/'hasta': el cursor persiste en UTC genuino.
    desde_api = api_wallclock_chile_as_utc(desde)
    hasta_api = api_wallclock_chile_as_utc(hasta)
    print(f"Ventana API (hora Chile expresada en Z): "
          f"{iso(desde_api)} → {iso(hasta_api)}", flush=True)
    publicaciones = fetch_publications(ticket, desde_api, hasta_api)
    cambios = fetch_changes(ticket, desde_api, hasta_api)
    items = [item for item in publicaciones + cambios if pertenece_piloto(item)]
    fuera_periodo = len(publicaciones) + len(cambios) - len(items)
    unique = guardar_versiones(db, items)
    db.save_cursor(hasta, len(unique), fuente=RECENT_CURSOR)
    nuevas_hoy = sum(1 for record in unique.values()
                    if record.get("fecha_publicacion")
                    and parse_dt(record["fecha_publicacion"]).astimezone(CHILE_TZ).date()
                    == now.astimezone(CHILE_TZ).date())
    print(f"Actualidad OK: publicaciones_en_ventana={len(publicaciones)}, "
          f"cambios_en_ventana={len(cambios)}, "
          f"oportunidades_distintas={len(unique)}, "
          f"fuera_del_piloto={fuera_periodo}, "
          f"publicadas_hoy_en_ventana={nuevas_hoy}", flush=True)
    return len(unique)


def main():
    parser = argparse.ArgumentParser(description="FARO Compra Ágil → Supabase")
    parser.add_argument("--modo", choices=("historico", "actualidad"),
                        default="historico")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and not horario_operativo(now):
        print("Fuera de horario FARO (America/Santiago). Sin consultas.", flush=True)
        return
    ticket = os.environ["CHILECOMPRA_TICKET"]
    db = Store()
    if db.request("rpc/faro_margen_ingesta", "POST", data={}) is not True:
        raise RuntimeError("FARO pausado por espacio. No se consultó la API ni se avanzó el cursor.")
    if args.modo == "actualidad":
        monitor_actualidad(db, ticket, now)
    else:
        deadline = time.monotonic() + MAX_RUNTIME_SECONDS
        recover_backlog(db, ticket, now, deadline=deadline)


if __name__ == "__main__":
    main()
