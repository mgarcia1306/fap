"""Motor FARO independiente. Simulación por defecto; sin envío de alertas."""
from collections import defaultdict, deque
import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from chilecompra import consultar, obtener_json, etapa, PausaAPI, SinReserva
from urllib.parse import quote
from monitor_supabase import Store, API_URL, parse_dt, fecha_chile
from matching_alertas import evaluar, clave_alerta, prioridad
from perfiles_alertas import cargar_perfiles, proxima_entrega, URL_RADAR
from evaluacion_incremental import EstadoIncremental

def huella(raw):
    return hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

def detalle_minimo(response, codigo):
    p = response.get("payload")
    if response.get("success") != "OK" or not isinstance(p, dict) or p.get("codigo") != codigo:
        raise ValueError("Detalle inválido")
    productos = p.get("productos_solicitados")
    if not isinstance(productos, list) or any(not isinstance(x, dict) for x in productos):
        raise ValueError("Productos inválidos")
    entrega = p.get("entrega") or {}
    orden = p.get("orden_compra")
    # El detalle v2 anida la OC. El formato plano sigue legible en respuestas antiguas.
    oc = orden.get("id_orden_compra") if isinstance(orden, dict) else None
    if "orden_compra" not in p:
        oc = p.get("id_orden_compra")
    oc = str(oc) if oc is not None else ""
    id_oc = int(oc) if re.fullmatch(r"[1-9][0-9]{0,18}", oc) else None
    if id_oc is not None and id_oc >= 2**63:
        id_oc = None
    return dict(descripcion=p.get("descripcion"), productos_solicitados=[
        {k:v for k,v in x.items() if k in ("codigo_producto","nombre_producto","nombre","descripcion","cantidad","unidad","unidad_medida","especificaciones")} for x in productos],
        direccion_entrega=entrega.get("direccion_entrega"), plazo_entrega_dias=entrega.get("plazo_entrega_dias"),
        id_orden_compra=id_oc, documentos=[
        {k:v for k,v in x.items() if k in ("id","nombre")} for x in (p.get("documentos") or [])])

def vigente(payload, fila):
    # La ficha puede haber cambiado durante una pausa del monitor.
    estado = (payload.get("estado") or {}).get("codigo")
    llamado = (payload.get("convocatoria") or {}).get("estado_convocatoria")
    fechas = payload.get("fechas") or {}
    if estado != "publicada" or str(llamado) != str(fila["convocatoria"]) or fechas.get("fecha_cancelacion"):
        return False
    # Ambas respuestas de v2 expresan hora de pared de Chile. El listado
    # persiste esta representación en UTC y el detalle puede omitir segundos.
    for campo in ("fecha_cierre","fecha_ultimo_cambio"):
        if not fechas.get(campo) or not fila.get(campo):
            return False
        if str(fechas[campo])[:16].replace(" ","T") != str(fila[campo])[:16].replace(" ","T"):
            return False
    return True


def fetch_detail(ticket, codigo):
    # La cuota se reserva en consultar() antes de cada intento físico.
    return obtener_json(API_URL + "/" + quote(codigo,safe=""),ticket)


def candidatos(db, region=None, perfiles=None, solo_cache=False):
    filtro = None
    if perfiles is not None:
        activos = [perfil for perfil in perfiles if perfil["activo"]]
        if not activos:
            return []
        if all(perfil["regiones"] for perfil in activos):
            regiones = sorted({r for perfil in activos for r in perfil["regiones"]})
            if region is not None and region not in regiones:
                return []
            filtro = "in.(" + ",".join(map(str, regiones)) + ")"
    if region is not None:
        filtro = f"eq.{region}"
    rows = []
    ultimo = 0
    while True:
        params = {"select":"*", "id":f"gt.{ultimo}", "order":"id.asc", "limit":200}
        if solo_cache:
            params["productos_solicitados"] = "not.is.null"
        if filtro:
            params["region_codigo"] = filtro
        page = db.request("faro_candidatos", params=params)
        rows.extend(page)
        if len(page) < 200:
            break
        ultimo = page[-1]["id"]
    return sorted(rows, key=lambda r:(parse_dt(r["fecha_cierre"]),r["id"]))

def alternar_regiones(filas, ahora):
    """Conserva la urgencia dentro de cada región y rota el primer turno."""
    grupos = defaultdict(deque)
    for fila in filas:
        grupos[fila["region_codigo"]].append(fila)
    if not grupos:
        return
    regiones = deque(sorted(grupos, key=lambda codigo: (codigo is None, codigo)))
    regiones.rotate(-(int(ahora.timestamp()) // 900 % len(regiones)))
    while regiones:
        region = regiones.popleft()
        yield grupos[region].popleft()
        if grupos[region]:
            regiones.append(region)


class Encolador:
    """Agrupa intentos sin cambiar la identidad ni el turno de una alerta."""
    LIMITE = 100

    def __init__(self,db,result,por_lotes):
        self.db, self.result, self.por_lotes = db,result,por_lotes
        self.pendientes = []

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        # Conservar el progreso previo aun si una ficha posterior falla.
        self.vaciar()

    def agregar(self,args):
        self.pendientes.append(args)
        if not self.por_lotes or len(self.pendientes)>=self.LIMITE:
            self.vaciar()

    def vaciar(self):
        lote, self.pendientes = self.pendientes, []
        if not lote:
            return
        self.result["llamadas_encolar"] += 1
        if len(lote)==1:
            cantidad = int(self.db.request("rpc/faro_encolar","POST",data=lote[0]))
        else:
            # No reintentar individualmente una respuesta incierta: la
            # transacción puede haberse confirmado; la clave SQL conserva
            # la idempotencia en el siguiente ciclo.
            cantidad = self.db.request("rpc/faro_encolar_lote","POST",data={"p_alertas":lote})
            if type(cantidad) is not int or not 0<=cantidad<=len(lote):
                raise ValueError("Respuesta de encolado por lotes inválida")
        self.result["encoladas"] += cantidad


def run(db, region=None, limite=5, ejecutar=False, ticket=None, fetch=fetch_detail,
        perfiles=None, persistir=False, ahora=None, inmediato=False, encolar_por_lotes=False,
        estado_incremental=None):
    if not 0 <= limite <= 5:
        raise ValueError("Límite piloto: 0 a 5")
    if ejecutar and not ticket:
        raise ValueError("Falta ticket")
    ahora = ahora or datetime.now(timezone.utc)
    result = dict.fromkeys(("candidatos","cache","pendientes","consultas","guardados","errores",
                            "coincidencias","encoladas","descartadas","sin_senal","desactualizadas","aplazadas","desde_api",
                            "llamadas_encolar","prioridades_calculadas","prioridades_reutilizadas",
                            "evaluaciones_calculadas","evaluaciones_reutilizadas"), 0)
    if perfiles == []:
        return result
    presupuesto_agotado = False
    with etapa("candidatas"):
        filas = candidatos(db, region, perfiles)
    estado = EstadoIncremental.abrir(estado_incremental,perfiles,filas,region,inmediato)
    turnos = {p["id"]: ahora if inmediato else proxima_entrega(p,ahora) for p in perfiles or []}
    grupos = defaultdict(list)
    por_fila = {}
    for row in filas:
        result["candidatos"] += 1
        if str(row["convocatoria"]) not in ("1","2"):
            result["pendientes"] += 1
            continue
        registro = estado.fila(row) if estado else None
        compatibles = []
        nivel = 1 if perfiles is None else 0
        for i,perfil in enumerate(perfiles or []):
            if registro is None:
                result["prioridades_calculadas"] += 1
                puntos = prioridad(perfil,row)
            else:
                puntos = registro.prioridad(i,lambda:prioridad(perfil,row),result)
            if puntos < 0:
                continue
            disponible = turnos[perfil["id"]]
            if ((perfil.get("vence") and disponible >= perfil["vence"])
                    or disponible >= fecha_chile(row["fecha_cierre"])):
                continue
            compatibles.append((i,perfil,disponible))
            nivel = max(nivel,puntos)
        if perfiles is not None and not compatibles:
            result["descartadas"] += 1
            continue
        por_fila[row["id"]] = compatibles
        if row["productos_solicitados"] is not None:
            grupos[5].append(row)
        elif nivel:
            grupos[nivel].append(row)
        else:
            result["sin_senal"] += 1
            result["pendientes"] += 1

    # Caché vigente primero. Alternar regiones sólo entre compras de igual prioridad.
    orden = (row for nivel in sorted(grupos,reverse=True)
             for row in alternar_regiones(grupos[nivel],ahora))
    with Encolador(db,result,encolar_por_lotes) as encolador:
        for row in orden:
            compatibles = por_fila[row["id"]]
            detail = row
            if row["productos_solicitados"] is None:
                # Confirmar las coincidencias en caché antes de consultar detalles.
                encolador.vaciar()
                result["pendientes"] += 1
                if not ejecutar or presupuesto_agotado or result["consultas"] >= limite:
                    continue
                args = {"p_id":row["id"], "p_version":row["version"]}
                def intento():
                    result["consultas"] += 1
                    return fetch(ticket,row["codigo"])
                try:
                    respuesta = consultar(db,"detalle",intento,reserva=args)
                    result["desde_api"] += 1
                    detail = detalle_minimo(respuesta,row["codigo"])
                    if perfiles is not None and not vigente(respuesta["payload"],row):
                        result["desactualizadas"] += 1
                        continue
                except SinReserva:
                    presupuesto_agotado = db.request("faro_cupos_detalle")[0]["libres"] == 0
                    continue
                except PausaAPI as exc:
                    result["aplazadas"] += 1
                    result["restriccion"] = str(exc)
                    presupuesto_agotado = True
                    continue
                except Exception as exc:
                    result["tipo_error"] = type(exc).__name__
                    if getattr(exc,"code",None):
                        result["estado_http"] = exc.code
                    result["errores"] += 1
                    presupuesto_agotado = True
                    continue
                if not db.request("rpc/faro_guardar_detalle","POST",data=dict(args,
                        p_cambio=row["fecha_ultimo_cambio"],p_detalle=detail)):
                    continue
                result["guardados"] += 1
                result["pendientes"] -= 1
            else:
                result["cache"] += 1
            if not detail.get("productos_solicitados"):
                result["pendientes"] += 1
                continue
            hubo_match = False
            registro = estado.actuales.get(row["id"]) if estado and detail is row else None
            for i,perfil,disponible in compatibles:
                if registro is None:
                    result["evaluaciones_calculadas"] += 1
                    coincide = evaluar(perfil,row,detail)
                else:
                    coincide = registro.evaluar(i,lambda:evaluar(perfil,row,detail),result)
                if not coincide:
                    continue
                hubo_match = True
                cliente, oid, llamado = clave_alerta(perfil["id"],row["id"],int(row["convocatoria"]))
                result["coincidencias"] += 1
                if persistir:
                    encolador.agregar({
                        "p_cliente":cliente,"p_id":oid,"p_llamado":llamado,"p_version":row["version"],
                        "p_plan":perfil["plan"],"p_fecha":disponible.isoformat()})
            if perfiles is not None and not hubo_match:
                result["descartadas"] += 1
    if estado and not result["errores"]:
        estado.guardar()
    return result

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--region",type=int,choices=range(1,17))
    p.add_argument("--limite",type=int,default=5)
    p.add_argument("--enriquecer",action="store_true")
    p.add_argument("--encolar",action="store_true")
    p.add_argument("--borradores",help="Directorio privado para correos .eml disponibles")
    p.add_argument("--plantilla",help="Ruta a correo_oportunidades.html")
    a = p.parse_args()
    if os.environ.get("SUPABASE_URL","").rstrip("/") != URL_RADAR:
        p.error("SUPABASE_URL debe corresponder a radar_faro")
    perfiles = cargar_perfiles()
    with etapa("evaluacion"):
        resultado = run(Store(),a.region,a.limite,a.enriquecer,os.getenv("CHILECOMPRA_TICKET"),
                    perfiles=perfiles,persistir=a.encolar,
                    encolar_por_lotes=os.getenv("FARO_ENCOLAR_LOTE")=="1",
                    estado_incremental=os.getenv("FARO_ESTADO_INCREMENTAL"))
    resultado["perfiles_elegibles"] = len(perfiles)
    if a.borradores and perfiles:
        from reporte_alertas import preparar_pendientes
        resultado["borradores"] = preparar_pendientes(Store(),perfiles,a.borradores,
                datetime.now(timezone.utc),a.plantilla,a.region)
    print(json.dumps(resultado))
    if resultado["errores"]:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
