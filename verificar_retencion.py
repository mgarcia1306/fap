"""Verificación piloto de retención. No archiva ni elimina registros."""
import json
import os
from datetime import datetime
from urllib.error import HTTPError
from monitor_supabase import Store, CHILE_TZ
from motor_alertas import fetch_detail

CODIGO = "2724-1074-COT26"
URL = "https://kqoxbbhazxlnqifzvfzh.supabase.co"

def comparar(raw, response, ahora):
    p = response.get("payload")
    if response.get("success") != "OK" or not isinstance(p, dict):
        return False
    if p.get("codigo") != raw.get("codigo"):
        return False
    for item in (raw, p):
        if (item.get("estado") or {}).get("codigo") != "desierta":
            return False
        if str((item.get("convocatoria") or {}).get("estado_convocatoria")) != "2":
            return False
    def minuto(value):
        if not isinstance(value, str) or not value:
            raise ValueError("Fecha ausente")
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None, second=0, microsecond=0)
    try:
        fechas = p.get("fechas") or {}
        originales = raw.get("fechas") or {}
        for key in ("fecha_publicacion", "fecha_ultimo_cambio", "fecha_cierre"):
            if minuto(fechas.get(key)) != minuto(originales.get(key)):
                return False
        for key in ("fecha_cierre_primer_llamado", "fecha_cierre_segundo_llamado"):
            if minuto(p["convocatoria"].get(key)) != minuto(originales.get(key)):
                return False
        if fechas.get("fecha_cancelacion") is not None:
            return False
        cierre = minuto(p["convocatoria"]["fecha_cierre_segundo_llamado"])
        return cierre.replace(tzinfo=CHILE_TZ) < ahora
    except (ValueError, TypeError, KeyError, AttributeError):
        return False

def run(db, ticket, fetch=fetch_detail):
    rows = db.request("oportunidades", params={"codigo":"eq."+CODIGO,"fuente":"eq.compra_agil_v2","select":"id,datos_originales"})
    if len(rows) != 1:
        return "candidato_ausente"
    row = rows[0]
    if not db.request("rpc/faro_reservar_retencion", "POST", data={"p_id":row["id"]}):
        return "reserva_denegada"
    response = fetch(ticket, CODIGO)
    if not comparar(row["datos_originales"], response, datetime.now(CHILE_TZ)):
        p = response.get("payload") or {}
        if not isinstance(p, dict):
            p = {}
        raw = row["datos_originales"]
        def campos(item):
            return {k:item.get(k) for k in ("codigo","estado","convocatoria","fechas")}
        print(json.dumps({"success":response.get("success"),"almacenado":campos(raw),"oficial":campos(p)},ensure_ascii=False))
        return "discrepancia"
    actual = db.request("oportunidades", params={"id":"eq."+str(row["id"]),"select":"id,datos_originales"})
    if actual != rows:
        return "cambio_concurrente"
    return "coincidencia_oficial"

if __name__ == "__main__":
    if os.environ.get("SUPABASE_URL","").rstrip("/") != URL:
        raise SystemExit("Proyecto incorrecto")
    try:
        resultado = run(Store(), os.environ["CHILECOMPRA_TICKET"])
    except HTTPError as exc:
        print(json.dumps({"http_status":exc.code,"retry_after":exc.headers.get("Retry-After") if exc.headers else None}))
        resultado = "error_HTTPError"
    except Exception as exc:
        resultado = "error_" + type(exc).__name__
    print(json.dumps({"codigo":CODIGO,"resultado":resultado}))
    raise SystemExit(0 if resultado == "coincidencia_oficial" else 1)
