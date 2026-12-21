"""Prepara el correo como archivo .eml, sin transporte SMTP."""
from email.message import EmailMessage
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
from html import escape
from io import BytesIO
from pathlib import Path
import re
from urllib.parse import quote

REGIONES = {
    1:"Tarapacá",2:"Antofagasta",3:"Atacama",4:"Coquimbo",5:"Valparaíso",
    6:"O’Higgins",7:"Maule",8:"Biobío",9:"La Araucanía",10:"Los Lagos",
    11:"Aysén",12:"Magallanes",13:"Metropolitana",14:"Los Ríos",15:"Arica y Parinacota",16:"Ñuble",
}


def ubicacion(fila, compacto=False):
    from matching_alertas import normalizar
    compradora = fila.get("region_codigo")
    valor = fila.get("direccion_entrega")
    direccion = valor.strip() if isinstance(valor,str) else ""
    avisos = [] if compacto else ["Región del organismo comprador: "+REGIONES.get(compradora,"sin informar")+
              ". Esta ubicación no confirma el lugar de entrega."]
    if direccion:
        avisos.append(("" if compacto else "Dirección informada en la ficha: ")+direccion+("." if compacto and not direccion.endswith(".") else ""))
    texto = normalizar(direccion).replace("’","'").replace("bio bio","biobio")
    regiones = {id_ for id_,nombre in REGIONES.items()
                if re.search(r"\bregion\s+(?:(?:de|del|de la)\s+)?"+
                             re.escape(normalizar(nombre).replace("’","'"))+r"\b",texto)}
    regiones.update(int(n) for n in re.findall(r"\bregion\s+(?:n[°º]?\s*)?0?([1-9]|1[0-6])\b",texto))
    if not direccion:
        avisos.append("Dirección de entrega sin informar.")
    elif len(regiones)!=1 or len(direccion.split())<3:
        avisos.append("Ubicación de entrega por confirmar.")
    if regiones and compradora in REGIONES and regiones-{compradora}:
        avisos.append("Atención: la ficha indica una región de entrega distinta de la compradora.")
    if not compacto:
        avisos.append("Como proveedor, revisa las condiciones y los adjuntos antes de cotizar.")
    return " ".join(avisos)


def monto_formateado(valor, moneda):
    if valor is None or valor == "":
        return "No disponible"
    try:
        n = Decimal(str(valor))
        if not n.is_finite():
            return "No disponible"
        entero, _, fraccion = format(n, ",f").partition(".")
        cifra = entero.replace(",", ".")
        if fraccion.rstrip("0"):
            cifra += "," + fraccion.rstrip("0")
    except (InvalidOperation, ValueError):
        return str(valor) + (" " + str(moneda) if moneda else "")
    return ("$" if moneda == "CLP" else "") + cifra + (" " + str(moneda) if moneda else "")


def competencia_formateada(fila):
    """No confundir cantidad de ofertas con proveedores únicos ni desconocido con 0."""
    ofertas = fila.get("total_ofertas_recibidas")
    if type(ofertas) is int and ofertas >= 0:
        return f"{ofertas} oferta" + (" recibida" if ofertas == 1 else "s recibidas")
    participantes = fila.get("proveedores_participantes")
    if type(participantes) is int and participantes >= 0:
        return f"{participantes} proveedor(es) participantes"
    return "No disponible"


def requisitos_confirmados(fila):
    """Solo informar flags booleanos verdaderos de la ficha; ausente no equivale a falso."""
    flags = fila.get("flags")
    if not isinstance(flags, dict):
        return []
    opciones = (
        ("considera_requisitos_impacto_social_economico", "Considera requisitos de impacto social y económico"),
        ("considera_requisitos_medioambientales", "Considera requisitos medioambientales"),
    )
    return [etiqueta for clave, etiqueta in opciones if flags.get(clave) is True]


def preparar_correo(cliente, filas, plantilla=None, *, valoracion_demo=False):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment
    from openpyxl.worksheet.table import Table, TableStyleInfo
    if not filas:
        raise ValueError("Reporte vacío")
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Compras Ágiles"
    zona = ZoneInfo("America/Santiago")
    tarjetas = defaultdict(list)
    def fecha_local(valor):
        if not valor:
            return None
        fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        # Las fechas de publicación y cierre v2 son horas de pared de Chile
        # almacenadas en radar como UTC. Evitar descontar el desfase por segunda vez.
        return fecha.replace(tzinfo=None)

    def mostrar(valor):
        return escape(str(valor)) if valor is not None and valor != "" else "No disponible"

    hoja.append(["Código","Título","Región compradora","Cierre","Llamado","URL","Organismo","Monto disponible","Moneda","Publicación (Chile)","Proveedores participantes","Productos de tu perfil","Entrega según la ficha"])
    for fila in filas:
        lineas = fila.get("coincidentes") or []
        productos = " · ".join(str(p.get("descripcion") or p.get("nombre") or
                            p.get("nombre_producto") or p.get("codigo_producto"))[:240] for p in lineas)
        resumen = (f'<div style="margin:3px 0;"><strong>Coincidencia con tu perfil:</strong> '
                   f'{len(lineas)} de {len(fila["productos_solicitados"])} líneas · {mostrar(productos)}</div>') if lineas else ""
        hoja.append([fila["codigo"],fila["titulo"],fila["region_codigo"],fecha_local(fila["fecha_cierre"]),
                     int(fila["convocatoria"]),"Abrir ficha",fila.get("organismo"),fila.get("monto"),
                     fila.get("moneda"),fecha_local(fila.get("fecha_publicacion")),fila.get("proveedores_participantes"),productos[:32000],ubicacion(fila)[:32000]])
        for celda in hoja[hoja.max_row]:
            if isinstance(celda.value,str):
                celda.data_type = "s"
            celda.alignment = Alignment(wrap_text=True,vertical="top")
        link = hoja.cell(hoja.max_row,6)
        link.hyperlink = "https://buscador.mercadopublico.cl/ficha?code="+quote(fila["codigo"],safe="")
        link.style = "Hyperlink"
        hoja.cell(hoja.max_row,8).number_format = '#,##0.##'
        for columna in (4,10):
            hoja.cell(hoja.max_row,columna).number_format = 'dd-mm-yyyy hh:mm'
        cierre = fecha_local(fila["fecha_cierre"])
        cierre_texto = cierre.strftime("%d-%m-%Y · %H:%M") if cierre else None
        publicacion = fecha_local(fila.get("fecha_publicacion"))
        publicacion_texto = publicacion.strftime("%d-%m-%Y · %H:%M") if publicacion else None
        llamado = {"1": "Primer llamado", "2": "Segundo llamado"}.get(str(fila["convocatoria"]), str(fila["convocatoria"]))
        participantes = fila.get("proveedores_participantes")
        competencia = competencia_formateada(fila)
        requisitos = "".join(
            f'<div style="margin:3px 0;padding:6px 8px;background:#edf5fc;color:#163d72;font-size:13px;">{escape(etiqueta)}</div>'
            for etiqueta in requisitos_confirmados(fila))
        descripcion = fila.get("descripcion")
        solicitud = " ".join(str(descripcion).split()) if descripcion else None
        if solicitud and len(solicitud) > 1200:
            solicitud = solicitud[:1200].rsplit(" ", 1)[0] + "… (consulta la ficha completa)"
        tarjetas[fila["region_codigo"]].append(
            f'<div class="faro-opportunity" style="margin:0 0 12px;padding:11px 12px;border:1px solid #dce5ed;border-left:4px solid #1d4c8c;line-height:1.42;break-inside:avoid;page-break-inside:avoid;overflow-wrap:break-word;">'
            f'<h4 style="font-size:16px;line-height:1.3;color:#000f31;margin:0 0 4px;">{mostrar(fila["titulo"])}</h4>'
            f'<div style="color:#46576b;margin:0 0 7px;font-size:12px;">{mostrar(fila["codigo"])} · {mostrar(fila.get("organismo"))}</div>'
            f'<div style="margin:0 0 3px;"><strong>Publicación (Chile):</strong> {mostrar(publicacion_texto)}</div>'
            f'<div style="margin:0 0 3px;"><strong>Cierre (Chile):</strong> {mostrar(cierre_texto)}</div>'
            f'<div style="margin:0 0 3px;"><strong>Monto:</strong> {mostrar(monto_formateado(fila.get("monto"),fila.get("moneda")))}</div>'
            f'<div style="margin:0 0 5px;"><strong>Convocatoria:</strong> {mostrar(llamado)} · <strong>Competencia:</strong> {mostrar(competencia)}</div>'
            f'<div style="margin:7px 0 5px;"><strong>Solicitud:</strong> {mostrar(solicitud)}</div>'
            f'{requisitos}{resumen}<div style="margin:3px 0 8px;font-size:12px;color:#46576b;"><strong>Entrega:</strong> {mostrar(ubicacion(fila,compacto=True))}</div>'
            f'<div align="right"><a href="{escape(link.hyperlink.target, quote=True)}" style="display:inline-block;padding:6px 10px;background:#eef7fc;border:1px solid #1d4c8c;border-radius:3px;color:#163d72;text-decoration:underline;font-weight:bold;font-size:12px;">Ver en Mercado Público</a></div></div>'
        )
        hoja.row_dimensions[hoja.max_row].height = 115
    for columna, ancho in zip("ABCDEFGHIJKLM",(23,45,18,30,12,18,36,22,13,24,22,48,62)):
        hoja.column_dimensions[columna].width = ancho
    tabla = Table(displayName="TablaCompraAgil",ref=hoja.dimensions)
    tabla.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2",showRowStripes=True)
    hoja.add_table(tabla)
    salida = BytesIO()
    libro.save(salida)
    mensaje = EmailMessage()
    mensaje["Subject"] = "FARO | Oportunidades de Compra Ágil"
    mensaje.set_content(f"{cliente}, adjuntamos {len(filas)} oportunidades.")
    plantilla = plantilla or Path(__file__).parent/"templates"/"correo_oportunidades.html"
    if plantilla:
        ahora = datetime.now(zona)
        valores = dict(fecha_informe=ahora.strftime("%d-%m-%Y · %H:%M"),anio_informe=ahora.year,cliente=cliente,cantidad=len(filas),busqueda="Compra Ágil",nombre_producto="Productos de tu perfil",
                       oportunidades="oportunidad encontrada" if len(filas)==1 else "oportunidades encontradas",
                       region=", ".join(REGIONES.get(r,"Sin región informada") for r in sorted(tarjetas, key=lambda r:(r is None,r))))
        html = Path(plantilla).read_text(encoding="utf-8")
        html = re.sub(r"\{\{(\w+)\}\}",lambda m:escape(str(valores[m[1]])),html)
        detalle = []
        for region, items in sorted(tarjetas.items(), key=lambda item:(item[0] is None,item[0])):
            nombre_region = REGIONES.get(region,"Sin región informada")
            cantidad_region = "1 oportunidad" if len(items)==1 else f"{len(items)} oportunidades"
            detalle.append(f'<h3 style="color:#1d4c8c;background:#eef7fc;border-bottom:2px solid #1d4c8c;padding:7px 8px;font-size:16px;line-height:1.3;margin:15px 0 9px;break-after:avoid;page-break-after:avoid;">{mostrar(nombre_region)} · {cantidad_region}</h3>')
            detalle.extend(items)
        html = html.replace("<!-- oportunidades -->", "".join(detalle))
        muestra = ""
        if valoracion_demo:
            muestra = (
                '<div style="border-top:1px solid #dce5ed;margin:15px 0 0;padding:12px 0 0;text-align:center;">'
                '<p style="margin:0 0 5px;font-weight:bold;color:#000f31;">¿Qué tan útil te resultó este informe?</p>'
                '<p style="margin:0;color:#9d6900;font-size:19px;letter-spacing:2px;">★ 1 &nbsp; ★ 2 &nbsp; ★ 3 &nbsp; ★ 4 &nbsp; ★ 5</p>'
                '<p style="margin:5px 0 0;color:#596471;font-size:11px;">Vista de ejemplo; no registra valoraciones.</p></div>'
            )
        html = html.replace("<!-- valoracion_demo -->", muestra)
        mensaje.add_alternative(html,subtype="html")
        parte = mensaje.get_payload()[-1]
        for cid,archivo in (("logo_header","logo.png"),("faro_footer","faro.png")):
            if "cid:"+cid in html:
                imagen = Path(__file__).parent/"templates"/archivo
                parte.add_related(imagen.read_bytes(),maintype="image",subtype="png",cid="<"+cid+">")
    mensaje.add_attachment(salida.getvalue(),maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",filename="oportunidades.xlsx")
    return mensaje

def preparar_pendientes(db, perfiles, destino, ahora, plantilla=None,region=None):
    """Revalida vigencia, llamado y matching al preparar un borrador local."""
    import hashlib
    from matching_alertas import evaluar, productos_coincidentes
    from motor_alertas import candidatos
    candidatas = {f["id"]:f for f in candidatos(db, region, perfiles)}
    Path(destino).mkdir(exist_ok=True,parents=True,mode=0o700)
    total = 0
    for perfil in perfiles:
        filas = []
        offset = 0
        while True:
            pagina = db.request("faro_alertas",params={"select":"*",
                "cliente_id":"eq."+perfil["id"],"estado_entrega":"eq.pendiente","disponible_at":"lte."+ahora.isoformat(),
                "order":"oportunidad_id.asc,convocatoria.asc","limit":200,"offset":offset})
            for alerta in pagina:
                f = candidatas.get(alerta["oportunidad_id"])
                if (f and f["convocatoria"]==str(alerta["convocatoria"]) and
                        f.get("reapertura_id",0)==alerta.get("reapertura_id",0) and evaluar(perfil,f,f)):
                    filas.append(dict(f,coincidentes=productos_coincidentes(perfil,f)))
            if len(pagina)<200:
                break
            offset+=len(pagina)
        if filas:
            nombre = hashlib.sha256(perfil["id"].encode()).hexdigest()+".eml"
            mensaje = preparar_correo(perfil["id"],filas,plantilla)
            (Path(destino)/nombre).write_bytes(mensaje.as_bytes())
            total+=1
    return total

