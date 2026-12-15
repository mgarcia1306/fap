
import os
import time
from datetime import datetime, timedelta, timezone
from chilecompra import consultar, obtener_json, etapa
from monitor_supabase import Store, URL_RADAR
from urllib.parse import urlencode


API_URL = "https://api2.mercadopublico.cl/v2/compra-agil"

ticket = os.environ.get("CHILECOMPRA_TICKET")

if not ticket:
    raise SystemExit("Falta CHILECOMPRA_TICKET")


def formato_fecha(fecha):
    return fecha.isoformat(timespec="seconds").replace("+00:00", "Z")


# Consultamos solamente los últimos sesenta minutos
ahora = datetime.now(timezone.utc)
inicio = ahora - timedelta(minutes=60)

params = {
    "cambio_desde": formato_fecha(inicio),
    "cambio_hasta": formato_fecha(ahora),
    "tamano_pagina": 10,
    "numero_pagina": 1
}

url = API_URL + "?" + urlencode(params)

if os.environ["SUPABASE_URL"].rstrip("/") != URL_RADAR:
    raise SystemExit("Proyecto de radar incorrecto")
print("=== DIAGNÓSTICO FARO ===", flush=True)
print("Modo: intervalo de fechas reciente")
print(f"Desde: {formato_fecha(inicio)}")
print(f"Hasta: {formato_fecha(ahora)}")
print("Realizando una única solicitud...", flush=True)

tiempo_inicio = time.monotonic()

with etapa("diagnostico"):
    data = consultar(Store(),"diagnostico",lambda: obtener_json(url,ticket))
    duracion = time.monotonic() - tiempo_inicio
    print(f"Tiempo de respuesta {duracion:.2f} segundos")
    print("Respuesta correcta",data.get("success")=="OK")
    payload = data.get("payload") or {}
    print("Registros en la página",len(payload.get("items",[])))
    print("Total de resultados",(payload.get("paginacion") or {}).get("total_resultados"))
