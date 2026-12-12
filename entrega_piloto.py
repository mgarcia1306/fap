"""Envío extraordinario de un solo perfil de prueba, invocado manualmente."""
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
ORIGEN = "faro.radar@gmail.com"
EMPRESA = "FARO TEST — Servicios Ambientales"


def destinatario():
    correo = os.environ["FARO_PILOT_EMAIL"]
    if hashlib.sha256(correo.encode()).hexdigest() != DESTINO_SHA256:
        raise ValueError("Destinatario fuera del piloto")
    return correo


def perfil_piloto():
    destino = destinatario()
    filas = pagina_clientes(dict(select=COLUMNAS+",contacto,correo,nombre_empresa",
                                 correo="eq."+destino, limit=2))
    if len(filas) != 1 or filas[0]["nombre_empresa"] != EMPRESA or filas[0]["correo"] != destino:
        raise ValueError("Perfil de prueba ausente o ambiguo")
    perfil = perfil_comercial(filas[0], datetime.now(timezone.utc))
    if not perfil or perfil["plan"] != "prueba" or set(perfil["regiones"]) != {5,13}:
        raise ValueError("Perfil de prueba no elegible")
    return aplicar_catalogo(perfil), filas[0]["contacto"]


def entregar(db, perfil, contacto, smtp):
    destino = destinatario()
    ahora = datetime.now(timezone.utc)
    lote = make_msgid(domain="gmail.com")
    filas = []
    for f in candidatos(db, perfiles=[perfil]):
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
    vigente, _ = perfil_piloto()
    if vigente != perfil or any(parse_dt(f["fecha_cierre"]) <= datetime.now(timezone.utc) for f in filas):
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


if __name__ == "__main__":
    if os.environ["SUPABASE_URL"].rstrip("/") != URL_RADAR or os.environ["SMTP_USER"] != ORIGEN:
        raise SystemExit("Configuración de piloto incorrecta")
    perfil, contacto = perfil_piloto()
    db = Store()
    if os.getenv("SOLO_EVALUAR") == "1" and os.getenv("SOLO_ENTREGAR") == "1":
        raise SystemExit("Modos incompatibles")
    if os.getenv("SOLO_ENTREGAR") != "1":
        resumen = run(db, perfiles=[perfil], ejecutar=True, inmediato=True, ticket=os.environ["CHILECOMPRA_TICKET"])
        print(json.dumps(resumen), flush=True)
        if resumen["errores"]:
            raise SystemExit("Error consultando detalles")
        if not resumen["coincidencias"] or os.getenv("SOLO_EVALUAR") == "1":
            raise SystemExit(0)
    with smtplib.SMTP_SSL("smtp.gmail.com",465,context=ssl.create_default_context(),timeout=30) as smtp:
        smtp.login(ORIGEN,os.environ["SMTP_PASSWORD"])
        resultado = entregar(db,perfil,contacto,smtp)
        print(resultado.split(" ",1)[0] if resultado.startswith("aceptada ") else resultado,flush=True)
    if resultado.startswith("aceptada "):
        print("Recepción INBOX", confirmar_recepcion(resultado.split(" ",1)[1]))
