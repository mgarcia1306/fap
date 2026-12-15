"""Presupuesto común de Compra Ágil v2. Las métricas viven en Actions."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime, format_datetime
import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPRedirectHandler, Request


class PausaAPI(RuntimeError):
    """Reanudar en otro ciclo sin confirmar una ventana incompleta."""


class SinReserva(RuntimeError):
    """La oportunidad cambió, tiene una reserva reciente o no queda cupo."""


class SinRedireccion(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def obtener_json(url, ticket):
    # Una única solicitud. Nunca seguir un Location con el ticket.
    req = Request(url, headers={"ticket":ticket,"Accept":"application/json"})
    with build_opener(SinRedireccion()).open(req, timeout=35) as respuesta:
        return json.load(respuesta)


def retry_after(valor, ahora=None):
    if valor is None:
        return None, None
    valor = valor.strip()
    if valor.isascii() and valor.isdecimal():
        segundos = int(valor) if len(valor)<=18 else 10**18
        return segundos, segundos
    try:
        fecha = parsedate_to_datetime(valor)
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        delta = fecha - (ahora or datetime.now(timezone.utc))
        return max(0, math.ceil(delta.total_seconds())), format_datetime(fecha.astimezone(timezone.utc),usegmt=True)
    except (TypeError, ValueError, OverflowError):
        return None, "invalido"


metricas = Counter()


def registro(evento, **campos):
    print(json.dumps(dict(evento=evento, **campos),ensure_ascii=False),flush=True)


@contextmanager
def etapa(nombre):
    inicio = time.monotonic()
    base = metricas.copy()
    estado = "fallo"
    try:
        yield
        estado = "parcial" if metricas["aplazadas"]>base["aplazadas"] else "correcto"
    except PausaAPI:
        estado = "parcial"
        raise
    finally:
        valores = {k:round(metricas[k]-base[k],3) for k in
                   ("publicaciones","cambios","detalle","retencion","diagnostico","http_429",
                    "reintentos","espera_s","paginas","subdivisiones","aplazadas","api_s")}
        registro("etapa",etapa=nombre,estado=estado,segundos=round(time.monotonic()-inicio,3),**valores)


def esperar(segundos):
    inicio = time.monotonic()
    time.sleep(segundos)
    metricas["espera_s"] += time.monotonic()-inicio


def aplazar(recurso, motivo, hasta=None):
    metricas["aplazadas"] += 1
    registro("aplazada",recurso=recurso,motivo=motivo,hasta=hasta)
    print(f"::warning::ChileCompra {recurso} pendiente ({motivo}).",flush=True)
    raise PausaAPI(motivo)


def turno(db, recurso, reserva):
    espera = 0
    for _ in range(18):
        r = db.request("rpc/faro_api_tomar","POST",data=dict(p_recurso=recurso,**reserva))
        if r.get("turno"):
            return r["turno"]
        motivo = r["motivo"]
        if motivo=="sin_reserva":
            raise SinReserva()
        if motivo in ("pausa","tope_diario"):
            aplazar(recurso,motivo,r.get("hasta"))
        if motivo not in ("ocupado","espaciado"):
            raise RuntimeError("Respuesta inesperada del control de cuota")
        segundos = float(r["esperar"])+0.05
        espera += segundos
        if espera>40:
            break
        esperar(segundos)
    aplazar(recurso,"ocupado")


def consultar(db, recurso, accion, *, reserva=None):
    # La reserva de detalle es indivisible y vale para una única llamada.
    # Cada reintento de listado necesita su propio turno y presupuesto.
    listado = recurso in ("publicaciones","cambios")
    for intento in range(3 if listado else 1):
        token = turno(db,recurso,reserva or {})
        metricas[recurso] += 1
        if intento:
            metricas["reintentos"] += 1
        inicio = time.monotonic()
        estado, segundos, recibido = 0, None, None
        try:
            resultado = accion()
            estado = 200
        except HTTPError as exc:
            estado = exc.code
            segundos,recibido = retry_after((exc.headers or {}).get("Retry-After"))
            exc.close()
        except (TimeoutError, URLError):
            estado = 0
        finally:
            metricas["api_s"] += time.monotonic()-inicio
            cierre = db.request("rpc/faro_api_cerrar","POST", data=dict(
                p_turno=token,p_estado=estado,p_retry=segundos))
        if estado==200:
            return resultado
        if estado==429:
            metricas["http_429"] += 1
            demora = cierre["esperar"]
            registro("http_429",recurso=recurso,retry_after=recibido,
                     pausa_s=demora,hasta=cierre["hasta"],intento=intento+1)
            # Recuperar la misma página sin descargar otra vez las anteriores.
            # Un único reintento por proceso y solo con pausa acotada.
            if not (listado and intento==0 and demora<=120 and metricas["reintentos_429"]==0):
                aplazar(recurso,"http_429",cierre["hasta"])
            metricas["reintentos_429"] += 1
        elif listado and estado in (0,500,502,503,504,522) and intento<2:
            demora = max(5*(2**intento),segundos or 0)
            if demora>60:
                raise RuntimeError(f"HTTP {estado} en {recurso}, espera superior al ciclo")
        else:
            raise RuntimeError(f"HTTP {estado} en {recurso}" if estado else "Error de conexión con ChileCompra")
        registro("reintento",recurso=recurso,estado=estado,espera_s=demora)
        esperar(demora+0.1)
