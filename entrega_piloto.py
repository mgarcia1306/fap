"""Envíos independientes para los dos buzones de prueba, con una evaluación común."""
import hashlib
import json
import os
import smtplib
import ssl
from datetime import datetime, timezone
from email.utils import make_msgid

from matching_alertas import evaluar, productos_coincidentes
from monitor_supabase import Store, parse_dt
from motor_alertas import candidatos, run
from perfiles_alertas import aplicar_catalogo, COLUMNAS, URL_RADAR, pagina_clientes, perfil_comercial
from reporte_alertas import preparar_correo

DESTINO_SHA256 = "a746f66b525d9f5180b2760834811a83ca17a11d7fc7a5c994b2e76decbbc78f"
SEGUNDO_SHA256 = "017035a8332236a45482f99ba9d7fd3dbce705ad4cd6e313677a40dd6a3720ec"
PERMITIDOS = (DESTINO_SHA256, SEGUNDO_SHA256)
ORIGEN = "faro.radar@gmail.com"
EMPRESA = "FARO TEST — Servicios Ambientales"


def huella_destino(correo):
    return hashlib.sha256(correo.encode()).hexdigest() if isinstance(correo,str) else None


def destinatario(correo=None):
    if correo is None:
        correo = os.environ["FARO_PILOT_EMAIL"]
    if huella_destino(correo) not in PERMITIDOS:
        raise ValueError("Destinatario fuera del piloto")
    return correo


def perfil_piloto(correo=None):
    destino = destinatario(correo)
    filas = pagina_clientes(dict(select=COLUMNAS+",contacto,correo,nombre_empresa",
                                 correo="eq."+destino, limit=2))
    if not filas:
        return None
    if len(filas) != 1 or filas[0]["correo"] != destino:
        raise ValueError("Perfil de prueba ambiguo")
    perfil = perfil_comercial(filas[0], datetime.now(timezone.utc))
    if not perfil or perfil["plan"] != "prueba":
        return None
    if destino == ORIGEN and (filas[0]["nombre_empresa"] != EMPRESA or set(perfil["regiones"]) != {5,13}):
        raise ValueError("Cambió el perfil original")
    return aplicar_catalogo(perfil), filas[0]["contacto"]


def perfiles_piloto():
    # El segundo correo nunca se publica en el código ni en el registro de Actions.
    if destinatario() != ORIGEN:
        raise ValueError("Configuración de piloto incorrecta")
    destinos = {}
    params = dict(select="correo", estado="ilike.activo", acepta_alertas="is.true",
                  acepta_terminos="is.true", correo="like.*@gmail.com", order="rut_empresa.asc",
                  limit=200, offset=0)
    while True:
        pagina = pagina_clientes(params.copy())
        for fila in pagina:
            huella = huella_destino(fila.get("correo"))
            if huella in PERMITIDOS:
                if huella in destinos:
                    raise ValueError("Destinatario ambiguo")
                destinos[huella] = fila["correo"]
        if len(pagina) < params["limit"]:
            break
        params["offset"] += len(pagina)
    pilotos = []
    for huella in PERMITIDOS:
        if huella in destinos:
            destino = destinos[huella]
            datos = perfil_piloto(destino)
            if datos:
                pilotos.append((*datos,destino))
    if len({p["id"] for p,_,_ in pilotos}) != len(pilotos):
        raise ValueError("Cliente duplicado")
    return pilotos


def entregar(db, perfil, contacto, smtp, correo=None, compartidas=None):
    destino = destinatario(correo)
    ahora = datetime.now(timezone.utc)
    lote = make_msgid(domain="gmail.com")
    filas = []
    disponibles = candidatos(db, perfiles=[perfil]) if compartidas is None else compartidas
    for f in disponibles:
        if (str(f["convocatoria"]) not in ("1","2") or parse_dt(f["fecha_cierre"]) <= ahora
                or not evaluar(perfil, f, f)):
            continue
        db.request("rpc/faro_encolar","POST",data=dict(p_cliente=perfil["id"],p_id=f["id"],
            p_llamado=int(f["convocatoria"]),p_version=f["version"],p_plan=perfil["plan"],
            p_fecha=ahora.isoformat()))
        reserva = db.request("faro_alertas","PATCH",params=dict(cliente_id="eq."+perfil["id"],
            oportunidad_id="eq."+str(f["id"]),convocatoria="eq."+str(f["convocatoria"]),
            estado_entrega="eq.pendiente"), data=dict(estado_entrega="preparada",mensaje_id=lote),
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
    mensaje = preparar_correo(contacto,filas)
    mensaje["From"], mensaje["To"], mensaje["Message-ID"] = ORIGEN, destino, lote
    vigente = perfil_piloto(destino)
    if vigente != (perfil,contacto) or any(parse_dt(f["fecha_cierre"]) <= datetime.now(timezone.utc) for f in filas):
        actualizar("preparada","fallida")
        raise RuntimeError("Cambió la vigencia antes del envío")
    # La reserva incierta persiste aun si el proceso muere durante DATA.
    if len(actualizar("preparada","incierta")) != len(filas):
        raise RuntimeError("Reserva incompleta")
    try:
        smtp.send_message(mensaje, from_addr=ORIGEN, to_addrs=[destino])
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
        actualizar("incierta","fallida")
        raise
    if len(actualizar("incierta","aceptada")) != len(filas):
        raise RuntimeError("Conciliar aceptación SMTP")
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
    if modo not in ("evaluar","entregar","completo"):
        raise ValueError("Modo desconocido")
    perfiles = [perfil for perfil,_,_ in pilotos]
    print("Perfiles elegibles",len(perfiles),flush=True)
    if not perfiles:
        return
    if modo != "entregar":
        # Una única pasada por la unión de regiones y un presupuesto compartido.
        resumen = run(db, perfiles=perfiles, ejecutar=True, inmediato=True,
                      ticket=os.environ["CHILECOMPRA_TICKET"])
        print(json.dumps(resumen), flush=True)
        if resumen["errores"]:
            raise SystemExit("Error consultando detalles")
        if not resumen["coincidencias"] or modo == "evaluar":
            return
    compartidas = [f for f in candidatos(db,perfiles=perfiles) if f.get("productos_solicitados")]
    errores = 0
    for perfil,contacto,correo in pilotos:
        destino = destinatario(correo)
        numero = PERMITIDOS.index(huella_destino(destino))+1
        if not any(evaluar(perfil,f,f) for f in compartidas):
            print("Perfil",numero,"sin coincidencias")
            continue
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com",465,context=ssl.create_default_context(),timeout=30) as smtp:
                smtp.login(ORIGEN,os.environ["SMTP_PASSWORD"])
                resultado = entregar(db,perfil,contacto,smtp,destino,compartidas)
            print("Perfil",numero,"aceptada" if resultado.startswith("aceptada ") else resultado,flush=True)
            if destino == ORIGEN and resultado.startswith("aceptada "):
                print("Recepción INBOX",confirmar_recepcion(resultado.split(" ",1)[1]))
        except Exception as exc:
            # No imprimir respuestas SMTP con direcciones ni reenviar una entrega incierta.
            print("Revisar reserva del perfil",numero,type(exc).__name__,flush=True)
            errores += 1
    if errores:
        raise SystemExit("Hay entregas que requieren revisión")


if __name__ == "__main__":
    if os.environ["SUPABASE_URL"].rstrip("/") != URL_RADAR or os.environ["SMTP_USER"] != ORIGEN:
        raise SystemExit("Configuración de piloto incorrecta")
    evaluar_solo = os.getenv("SOLO_EVALUAR") == "1"
    entregar_solo = os.getenv("SOLO_ENTREGAR") == "1"
    if evaluar_solo and entregar_solo:
        raise SystemExit("Modos incompatibles")
    ciclo(Store(), perfiles_piloto(), "evaluar" if evaluar_solo else "entregar" if entregar_solo else "completo")
