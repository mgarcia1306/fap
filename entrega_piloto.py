"""Envíos independientes para los dos buzones de prueba, con una evaluación común."""
import hashlib
from chilecompra import etapa, metricas, registro
import json
import os
import smtplib
import ssl
from datetime import datetime, timezone
from email.utils import make_msgid
from uuid import uuid4
import informes_faro

from matching_alertas import evaluar, productos_coincidentes
from monitor_supabase import Store, fecha_chile
from motor_alertas import candidatos, run
from perfiles_alertas import aplicar_catalogo, COLUMNAS, URL_RADAR, pagina_clientes, perfil_comercial, cargar_planes, proxima_entrega, CHILE
from reporte_alertas import preparar_correo

DESTINO_SHA256 = "a746f66b525d9f5180b2760834811a83ca17a11d7fc7a5c994b2e76decbbc78f"
SEGUNDO_SHA256 = "017035a8332236a45482f99ba9d7fd3dbce705ad4cd6e313677a40dd6a3720ec"
PERMITIDOS = (DESTINO_SHA256, SEGUNDO_SHA256)
ORIGEN = "faro.radar@gmail.com"
EMPRESA = "FARO TEST — Servicios Ambientales"
# La protección del perfil ficticio original identifica su RUT, no su buzón.
RUT_ORIGINAL_SHA256 = "3d1aaeae77f942decbfdd9cdbc2e9ee1f6bfee61742dc0033a21ed01a88bd640"


def huella_destino(correo):
    return hashlib.sha256(correo.encode()).hexdigest() if isinstance(correo,str) else None


def destinatario(correo=None):
    if correo is None:
        correo = os.environ["FARO_PILOT_EMAIL"]
    if huella_destino(correo) not in PERMITIDOS:
        raise ValueError("Destinatario fuera del piloto")
    return correo


def perfil_piloto(rut, correo=None, planes=None):
    destino = destinatario(correo)
    if not isinstance(rut,str) or not rut:
        raise ValueError("Identificador de cliente inválido")
    filas = pagina_clientes(dict(select=COLUMNAS+",contacto,correo,nombre_empresa",
                                 rut_empresa="eq."+rut, limit=2))
    if not filas:
        return None
    if len(filas) != 1 or filas[0]["rut_empresa"] != rut or filas[0]["correo"] != destino:
        raise ValueError("Perfil de prueba ambiguo")
    # Releer también el horario del plan en la comprobación previa a SMTP.
    if planes is None:
        planes = cargar_planes()
    perfil = perfil_comercial(filas[0], datetime.now(timezone.utc), planes)
    if not perfil:
        return None
    # La identidad y el buzón se protegen; la cobertura comercial es editable
    # desde FARO y ya se valida en perfil_comercial.
    if huella_destino(rut) == RUT_ORIGINAL_SHA256 and (destino != ORIGEN or
            filas[0]["nombre_empresa"] != EMPRESA):
        raise ValueError("Cambió la identidad del perfil original")
    return aplicar_catalogo(perfil), filas[0]["contacto"]


def perfiles_piloto():
    # El segundo correo nunca se publica en el código ni en el registro de Actions.
    if destinatario() != ORIGEN:
        raise ValueError("Configuración de piloto incorrecta")
    clientes = {}
    params = dict(select="rut_empresa,correo", estado="ilike.activo", acepta_alertas="is.true",
                  acepta_terminos="is.true", correo="like.*@gmail.com", order="rut_empresa.asc",
                  limit=200)
    while True:
        pagina = pagina_clientes(params.copy())
        for fila in pagina:
            huella = huella_destino(fila.get("correo"))
            if huella in PERMITIDOS:
                rut = fila.get("rut_empresa")
                if not isinstance(rut,str) or not rut or rut in clientes:
                    raise ValueError("Identificador de cliente inválido o duplicado")
                clientes[rut] = fila["correo"]
        if len(pagina) < params["limit"]:
            break
        siguiente = "gt."+pagina[-1]["rut_empresa"]
        if siguiente == params.get("rut_empresa"):
            raise ValueError("Paginación de clientes sin avance")
        params["rut_empresa"] = siguiente
    planes = cargar_planes()
    pilotos = []
    for rut,destino in clientes.items():
        datos = perfil_piloto(rut,destino,planes)
        if datos:
            pilotos.append((*datos,destino))
    if len({p["id"] for p,_,_ in pilotos}) != len(pilotos):
        raise ValueError("Cliente duplicado")
    return pilotos


def clave_ficha(f):
    return (f["id"],str(f["convocatoria"]),f.get("reapertura_id",0))


def pendientes_para_entrega(db,perfil):
    # Consultar la cola independientemente de las coincidencias de esta ejecución.
    pendientes = []
    while True:
        pagina = db.request("faro_alertas",params=dict(cliente_id="eq."+perfil["id"],
            estado_entrega="eq.pendiente",
            select="oportunidad_id,convocatoria,reapertura_id,disponible_at,plan",
            order="oportunidad_id.asc,convocatoria.asc,reapertura_id.asc",limit=200,offset=len(pendientes)))
        pendientes.extend(pagina)
        if len(pagina)<200:
            break
    return pendientes


def fichas_pendientes(db,pendientes,cache):
    """Leer solamente fichas vigentes de la cola; compartir lecturas durante el ciclo."""
    ids = sorted({a["oportunidad_id"] for a in pendientes})
    faltantes = [oid for oid in ids if oid not in cache]
    for i in range(0,len(faltantes),100):
        lote = faltantes[i:i+100]
        filas = db.request("faro_candidatos",params={"select":"*",
            "id":"in.("+",".join(map(str,lote))+")",
            "productos_solicitados":"not.is.null"})
        # La vista devuelve como máximo una ficha vigente por oportunidad.
        vigentes = {f["id"]:f for f in filas if f.get("productos_solicitados")}
        cache.update({oid:vigentes.get(oid) for oid in lote})
    return [cache[oid] for oid in ids if cache[oid] is not None]


def listas_para_entrega(db,perfil,compartidas,ahora,*,pendientes=None):
    if pendientes is None:
        pendientes = pendientes_para_entrega(db,perfil)
    siguiente = proxima_entrega(perfil,ahora)
    fichas = {clave_ficha(f):f for f in compartidas}
    elegidas = []
    revisadas = cambios = cambios_plan = 0
    for alerta in pendientes:
        clave = alerta["oportunidad_id"],str(alerta["convocatoria"]),alerta["reapertura_id"]
        f = fichas.get(clave)
        if not f or fecha_chile(f["fecha_cierre"]) <= ahora or not evaluar(perfil,f,f):
            continue
        fecha = datetime.fromisoformat(alerta["disponible_at"].replace("Z","+00:00"))
        plan_anterior = alerta["plan"]
        cambia_plan = plan_anterior != perfil["plan"]
        # Un turno vencido sigue siendo válido solo bajo el mismo plan y horario.
        vigente = perfil["horarios"] is None or fecha.astimezone(CHILE).time() in perfil["horarios"]
        objetivo = fecha if not cambia_plan and fecha <= ahora and vigente else siguiente
        if (objetivo >= fecha_chile(f["fecha_cierre"]) or
                (perfil.get("vence") and objetivo >= perfil["vence"])):
            continue
        revisadas += 1
        if cambia_plan or fecha != objetivo:
            # Comparar el plan anterior y el instante previo; nunca tocar otra reserva.
            filtros = dict(cliente_id="eq."+perfil["id"],plan="eq."+plan_anterior,
                           oportunidad_id="eq."+str(clave[0]),convocatoria="eq."+clave[1],
                           reapertura_id="eq."+str(clave[2]),estado_entrega="eq.pendiente",
                           disponible_at="eq."+alerta["disponible_at"])
            datos = dict(disponible_at=objetivo.isoformat())
            if cambia_plan:
                datos["plan"] = perfil["plan"]
            filas = db.request("faro_alertas","PATCH",params=filtros,
                data=datos,prefer="return=representation")
            if len(filas)!=1:
                raise RuntimeError("La reserva cambió al reprogramar")
            cambios += 1
            cambios_plan += int(cambia_plan)
        if objetivo <= ahora:
            elegidas.append(f)
    print("Turno Chile",siguiente.isoformat(),"elegibles",revisadas,
          "reprogramadas",cambios,"cambios_plan",cambios_plan,"disponibles",len(elegidas),flush=True)
    return elegidas


def vigentes_en_radar(db,filas):
    # Contrastar el lote ya preparado con la versión vigente justo antes de SMTP.
    for i in range(0,len(filas),100):
        lote=filas[i:i+100]
        versiones=db.request("faro_candidatos",params={
            "select":"id,version,convocatoria,reapertura_id,fecha_cierre",
            "id":"in.("+",".join(str(f["id"]) for f in lote)+")"})
        if {clave_ficha(f):f["version"] for f in versiones} != {clave_ficha(f):f["version"] for f in lote}:
            return False
    return True


def entregar(db, perfil, contacto, smtp, correo=None, compartidas=None, programado=False):
    destino = destinatario(correo)
    ahora = datetime.now(timezone.utc)
    lote = make_msgid(domain="gmail.com")
    filas = []
    disponibles = candidatos(db, perfiles=[perfil]) if compartidas is None else compartidas
    for f in disponibles:
        if (str(f["convocatoria"]) not in ("1","2") or fecha_chile(f["fecha_cierre"]) <= ahora
                or not evaluar(perfil, f, f)):
            continue
        if not programado:
            db.request("rpc/faro_encolar","POST",data=dict(p_cliente=perfil["id"],p_id=f["id"],
                p_llamado=int(f["convocatoria"]),p_version=f["version"],p_plan=perfil["plan"],
                p_fecha=ahora.isoformat()))
        filtros=dict(cliente_id="eq."+perfil["id"],oportunidad_id="eq."+str(f["id"]),
                     convocatoria="eq."+str(f["convocatoria"]),estado_entrega="eq.pendiente",
                     plan="eq."+perfil["plan"],reapertura_id="eq."+str(f.get("reapertura_id",0)))
        if programado:
            filtros["disponible_at"]="lte."+ahora.isoformat()
        reserva = db.request("faro_alertas","PATCH",params=filtros,
            data=dict(estado_entrega="preparada",mensaje_id=lote,resultado_at=ahora.isoformat()),
            prefer="return=representation")
        if reserva:
            filas.append(dict(f,coincidentes=productos_coincidentes(perfil,f)))
    if not filas:
        return "sin oportunidades nuevas"
    def actualizar(anterior, estado):
        return db.request("faro_alertas","PATCH",params=dict(cliente_id="eq."+perfil["id"],
            mensaje_id="eq."+lote, estado_entrega="eq."+anterior),
            data=dict(estado_entrega=estado,resultado_at=datetime.now(timezone.utc).isoformat()),
            prefer="return=representation")
    numerar = os.getenv("FARO_INFORMES") == "1"
    try:
        if not numerar:
            mensaje = preparar_correo(contacto,filas)
            mensaje["From"], mensaje["To"], mensaje["Message-ID"] = ORIGEN, destino, lote
        vigente = perfil_piloto(perfil["id"],destino)
        if (vigente != (perfil,contacto) or not vigentes_en_radar(db,filas)
                or any(fecha_chile(f["fecha_cierre"]) <= datetime.now(timezone.utc) for f in filas)):
            raise RuntimeError("Cambió la vigencia antes del envío")
    except Exception:
        actualizar("preparada","pendiente")
        raise
    # Después de intentar reservar el folio no devolver filas a pendiente: una
    # respuesta perdida puede ocultar una reserva confirmada en el otro proyecto.
    # La conciliación usa el mismo Message-ID; nunca generar un informe nuevo.
    if numerar:
        numero = informes_faro.reservar(perfil,lote,filas)
        token = None
        if os.getenv("FARO_VALORACION_INFORMES") == "1":
            try:
                token = informes_faro.reservar_token_valoracion(lote)
            except Exception:
                # La valoración es opcional: una reserva no confirmada no
                # debe bloquear la entrega ni publicar un enlace inválido.
                print("Valoración omitida: reserva de token no confirmada",flush=True)
        mensaje = preparar_correo(contacto,filas,numero_informe=numero,token_valoracion=token)
        mensaje["From"], mensaje["To"], mensaje["Message-ID"] = ORIGEN, destino, lote
        if (perfil_piloto(perfil["id"],destino) != (perfil,contacto)
                or not vigentes_en_radar(db,filas)
                or any(fecha_chile(f["fecha_cierre"]) <= datetime.now(timezone.utc) for f in filas)):
            raise RuntimeError("Cambió la vigencia del informe reservado")
        intento = str(uuid4())
        if not informes_faro.iniciar(lote,intento):
            raise RuntimeError("Intento de informe no autorizado")
    # La reserva incierta persiste aun si el proceso muere durante DATA.
    if len(actualizar("preparada","incierta")) != len(filas):
        raise RuntimeError("Reserva incompleta")
    try:
        smtp.send_message(mensaje, from_addr=ORIGEN, to_addrs=[destino])
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
        if numerar:
            informes_faro.finalizar(lote,intento,"fallido")
        actualizar("incierta","fallida")
        raise
    if numerar:
        informes_faro.finalizar(lote,intento,"aceptado")
    if len(actualizar("incierta","aceptada")) != len(filas):
        raise RuntimeError("Conciliar aceptación SMTP")
    metricas["alertas_aceptadas"] += len(filas)
    metricas["mensajes_aceptados"] += 1
    return "aceptada " + lote


def confirmar_recepcion(mensaje_id):
    """Sólo busca el identificador recién enviado en la bandeja del piloto."""
    import imaplib
    import time
    if destinatario() != ORIGEN or not mensaje_id.startswith("<") or not mensaje_id.endswith("@gmail.com>"):
        raise ValueError("Envío fuera del piloto")
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com",993,ssl_context=ssl.create_default_context(),timeout=15) as imap:
            imap.login(ORIGEN,os.environ["SMTP_PASSWORD"])
            for espera in (3,8,15):
                time.sleep(espera)
                if imap.select("INBOX",readonly=True)[0] != "OK":
                    break
                estado,ids = imap.uid("SEARCH",None,"HEADER","Message-ID",'"'+mensaje_id+'"')
                if estado=="OK" and ids and ids[0]:
                    return "confirmada"
    except (OSError,imaplib.IMAP4.error):
        pass
    return "sin confirmar"


def ciclo(db, pilotos, modo):
    if modo not in ("evaluar","entregar","completo","programado","cola"):
        raise ValueError("Modo desconocido")
    perfiles = [perfil for perfil,_,_ in pilotos]
    print("Perfiles elegibles",len(perfiles),flush=True)
    if not perfiles:
        return
    programado = modo in ("programado","cola")
    errores = 0
    resumen = {}
    if modo not in ("entregar","cola"):
        try:
            with etapa("evaluacion"):
                resumen = run(db, perfiles=perfiles, ejecutar=True, inmediato=not programado,
                          persistir=programado, ticket=os.environ["CHILECOMPRA_TICKET"])
            print(json.dumps(resumen), flush=True)
            errores += resumen["errores"]
        except Exception as exc:
            print("Fallo de evaluación",type(exc).__name__,flush=True)
            errores += 1
        if modo=="evaluar":
            if errores:
                raise SystemExit("Error de evaluación")
            return
    base = metricas.copy()
    with etapa("entregas"):
        errores += despachar(db,pilotos,perfiles,programado)
    aceptadas = metricas["alertas_aceptadas"] - base["alertas_aceptadas"]
    estado = ("fallo" if errores else "parcial" if resumen.get("aplazadas") else "correcto")
    registro("comercial",estado=estado,encoladas=resumen.get("encoladas",0),
             alertas_aceptadas=aceptadas,mensajes_aceptados=metricas["mensajes_aceptados"]-base["mensajes_aceptados"],
             errores=errores)
    if errores:
        raise SystemExit("Hay entregas o evaluaciones que requieren revisión")


def despachar(db,pilotos,perfiles,programado):
    errores = 0
    cache = {}
    compartidas = None
    if not programado:
        # Los modos manuales también pueden descubrir y encolar desde la caché.
        with etapa("cache_entrega"):
            compartidas = [f for f in candidatos(db,perfiles=perfiles,solo_cache=True) if f.get("productos_solicitados")]
    for numero,(perfil,contacto,correo) in enumerate(pilotos,1):
        destino = destinatario(correo)
        try:
            if programado:
                pendientes = pendientes_para_entrega(db,perfil)
                with etapa("cache_entrega"):
                    fichas = fichas_pendientes(db,pendientes,cache)
                elegidas = listas_para_entrega(db,perfil,fichas,datetime.now(timezone.utc),
                                             pendientes=pendientes)
            else:
                elegidas = compartidas
            if not any(evaluar(perfil,f,f) for f in elegidas):
                print("Perfil",numero,"sin entregas disponibles")
                continue
            with smtplib.SMTP_SSL("smtp.gmail.com",465,context=ssl.create_default_context(),timeout=30) as smtp:
                smtp.login(ORIGEN,os.environ["SMTP_PASSWORD"])
                resultado = entregar(db,perfil,contacto,smtp,destino,elegidas,programado)
            print("Perfil",numero,"aceptada" if resultado.startswith("aceptada ") else resultado,flush=True)
            if destino == ORIGEN and resultado.startswith("aceptada "):
                print("Recepción INBOX",confirmar_recepcion(resultado.split(" ",1)[1]))
        except Exception as exc:
            # No imprimir respuestas SMTP con direcciones ni reenviar una entrega incierta.
            print("Revisar reserva del perfil",numero,type(exc).__name__,flush=True)
            errores += 1
    return errores


if __name__ == "__main__":
    if os.environ["SUPABASE_URL"].rstrip("/") != URL_RADAR or os.environ["SMTP_USER"] != ORIGEN:
        raise SystemExit("Configuración de piloto incorrecta")
    evaluar_solo = os.getenv("SOLO_EVALUAR") == "1"
    entregar_solo = os.getenv("SOLO_ENTREGAR") == "1"
    if evaluar_solo and entregar_solo:
        raise SystemExit("Modos incompatibles")
    modo = "cola" if os.getenv("FARO_SOLO_COLA") == "1" else (
        "programado" if os.getenv("FARO_PROGRAMADO") == "1" else
        "evaluar" if evaluar_solo else "entregar" if entregar_solo else "completo")
    print("Modo comercial",modo,flush=True)
    with etapa("perfiles"):
        pilotos = perfiles_piloto()
    with etapa("bestia_2"):
        ciclo(Store(), pilotos, modo)
