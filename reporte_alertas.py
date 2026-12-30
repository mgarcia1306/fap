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


def ubicacion(fila):
    from matching_alertas import normalizar
    compradora = fila.get("region_codigo")
    valor = fila.get("direccion_entrega")
    direccion = valor.strip() if isinstance(valor,str) else ""
    avisos = ["Región del organismo comprador: "+REGIONES.get(compradora,"sin informar")+
              ". Esta ubicación no confirma el lugar de entrega."]
    if direccion:
        avisos.append("Dirección informada en la ficha: "+direccion)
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
    avisos.append("Como proveedor, revisa las condiciones y los adjuntos antes de cotizar.")
    return " ".join(avisos)


VALORACIONES = (
    (1, "Insatisfecho", "Las oportunidades no coinciden con mis rubros.", "#b42318", "#fff1f0"),
    (2, "Medianamente satisfecho", "Solo algunas oportunidades coinciden con mis rubros.", "#8b5800", "#fff6db"),
    (3, "Satisfecho", "Las oportunidades coinciden con mis rubros.", "#167047", "#eff9f2"),
)
URL_VALORACION = "https://faro-testing.web.app/valoracion-informe.html"
REQUISITOS = (
    ("considera_requisitos_impacto_social_economico", "Considera requisitos de impacto social y económico"),
    ("considera_requisitos_medioambientales", "Considera requisitos medioambientales"),
)

def requisitos_confirmados(fila):
    return [texto for clave,texto in REQUISITOS if fila.get(clave) is True]

def nombre_region(codigo):
    try:
        return REGIONES.get(int(codigo), "Región sin informar")
    except (ValueError, TypeError):
        return "Región sin informar"

def monto_formateado(monto, moneda):
    if monto is None or monto == "" or isinstance(monto, bool):
        return "No disponible"
    try:
        valor = Decimal(str(monto))
        if not valor.is_finite():
            return "No disponible"
        entero, _, decimal = format(valor, ",f").partition(".")
        numero = entero.replace(",", ".")
        if decimal.rstrip("0"):
            numero += "," + decimal.rstrip("0")
        moneda = str(moneda or "").strip()
        return (("$" if moneda == "CLP" else "") + numero + (" " + moneda if moneda else ""))
    except (InvalidOperation, ValueError):
        return "No disponible"

def enlaces_valoracion(token):
    if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",token):
        raise ValueError("Token de valoración inválido")
    return [(v,t,d,c,b,f"{URL_VALORACION}#v={v}&t={token}") for v,t,d,c,b in VALORACIONES]

def bloque_valoracion(enlaces):
    if not enlaces:
        return ""
    filas = []
    for _,titulo,descripcion,color,fondo,url in enlaces:
        filas.append(
            f'<a href="{escape(url,quote=True)}" style="display:block;margin:8px 0;padding:10px 12px;'
            f'border:1px solid {color};border-left:5px solid {color};border-radius:4px;'
            f'background:{fondo};color:{color};text-decoration:none;">'
            f'<strong>{titulo}</strong><br><span style="font-size:12px;color:#26384a;">{descripcion}</span></a>')
    return ('<div class="faro-valorar" style="border-top:1px solid #dce5ed;margin:16px 0 0;padding:14px 0 0;">'
            '<h3 style="margin:0 0 6px;color:#000f31;font-size:16px;">Ayúdanos a mejorar FARO</h3>'
            '<p style="margin:0 0 8px;font-size:13px;">¿Qué tan relevantes fueron las oportunidades de este informe para tu empresa?</p>'
            + "".join(filas)
            + '<p style="font-size:12px;color:#596471;margin:8px 0 0;">Podrás confirmar tu valoración y dejar un comentario opcional.</p></div>')

def preparar_correo(cliente, filas, plantilla=None, *, numero_informe=None, token_valoracion=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment
    from openpyxl.worksheet.table import Table, TableStyleInfo
    if not filas:
        raise ValueError("Reporte vacío")
    if numero_informe is not None and (type(numero_informe) is not int or numero_informe < 1):
        raise ValueError("Número de informe inválido")
    if token_valoracion is not None and numero_informe is None:
        raise ValueError("Valoración requiere un informe numerado")
    enlaces = enlaces_valoracion(token_valoracion) if token_valoracion is not None else []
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

    def fecha_texto(valor):
        fecha = fecha_local(valor)
        return fecha.strftime("%d-%m-%Y · %H:%M") if fecha else "No disponible"

    hoja.append(["Código","Título","Región compradora","Cierre","Llamado","URL","Organismo","Monto disponible","Moneda","Publicación (Chile)","Proveedores participantes","Productos de tu perfil","Entrega según la ficha","Requisitos confirmados"])
    for fila in filas:
        lineas = fila.get("coincidentes") or []
        productos = " · ".join(str(p.get("descripcion") or p.get("nombre") or
                            p.get("nombre_producto") or p.get("codigo_producto"))[:240] for p in lineas)
        resumen = (f'Coincidencia en {len(lineas)} de {len(fila.get("productos_solicitados") or lineas)} líneas. '
                   f'{mostrar(productos)}<br>Revisa en la ficha las condiciones para cotizar.<br>') if lineas else ""
        hoja.append([fila["codigo"],fila["titulo"],fila["region_codigo"],fecha_local(fila["fecha_cierre"]),
                     int(fila["convocatoria"]),"Abrir ficha",fila.get("organismo"),fila.get("monto"),
                     fila.get("moneda"),fecha_local(fila.get("fecha_publicacion")),fila.get("proveedores_participantes"),productos[:32000],ubicacion(fila)[:32000],"; ".join(requisitos_confirmados(fila))])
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
        llamado = {"1":"Primer llamado","2":"Segundo llamado"}.get(str(fila["convocatoria"]),mostrar(fila["convocatoria"]))
        etiquetas = requisitos_confirmados(fila)
        requisitos = ('<div style="margin:8px 0;padding:6px 9px;background:#eef7fc;border-left:3px solid #1d4c8c;font-size:12px;color:#163d72;">'
                     + "".join(f'<div style="margin:3px 0;">{etiqueta}</div>' for etiqueta in etiquetas) + '</div>') if etiquetas else ""
        solicitud = fila.get("descripcion")
        descripcion = f'<div style="margin:5px 0;"><strong>Solicitud:</strong> {mostrar(solicitud)}</div>' if solicitud else ""
        tarjetas[fila["region_codigo"]].append(
            f'<div class="faro-opportunity" style="margin:0 0 16px;padding:12px;border:1px solid #dce5ed;border-left:3px solid #1d4c8c;line-height:1.42;break-inside:avoid;page-break-inside:avoid;overflow-wrap:break-word;">'
            f'<h4 style="font-size:16px;line-height:1.3;color:#000f31;margin:0 0 4px;">{mostrar(fila["titulo"])}</h4>'
            f'<div style="color:#46576b;margin:0 0 7px;font-size:12px;">{mostrar(fila["codigo"])} · {mostrar(fila.get("organismo"))}</div>'
            f'<div><strong>Publicado:</strong> {fecha_texto(fila.get("fecha_publicacion"))}</div>'
            f'<div><strong>Convocatoria:</strong> {llamado}</div>'
            f'<div><strong>Cierre (Chile):</strong> {fecha_texto(fila["fecha_cierre"])}</div>'
            f'<div><strong>Monto:</strong> {mostrar(monto_formateado(fila.get("monto"),fila.get("moneda")))}</div>'
            f'<div><strong>Proveedores participantes:</strong> {mostrar(fila.get("proveedores_participantes"))}</div>'
            f'{descripcion}{requisitos}<div style="margin:8px 0;">{resumen}{mostrar(ubicacion(fila))}</div>'
            f'<div align="right"><a href="{escape(link.hyperlink.target,quote=True)}" style="display:inline-block;padding:8px 12px;background:#16355b;border:1px solid #16355b;border-radius:4px;color:#fff;text-decoration:none;font-weight:bold;font-size:12px;">Abrir ficha en Mercado Público</a></div></div>'
        )
        hoja.row_dimensions[hoja.max_row].height = 115
    for columna, ancho in zip("ABCDEFGHIJKLMN",(23,45,18,30,12,18,36,22,13,24,22,48,62,50)):
        hoja.column_dimensions[columna].width = ancho
    tabla = Table(displayName="TablaCompraAgil",ref=hoja.dimensions)
    tabla.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2",showRowStripes=True)
    hoja.add_table(tabla)
    salida = BytesIO()
    libro.save(salida)
    mensaje = EmailMessage()
    mensaje["Subject"] = "FARO | Oportunidades de Compra Ágil"
    folio = f"Informe N.º {numero_informe:06d}" if numero_informe is not None else ""
    texto = f"{folio}\n{cliente}, adjuntamos {len(filas)} oportunidades." if folio else f"{cliente}, adjuntamos {len(filas)} oportunidades."
    if enlaces:
        texto += "\n\n¿Qué tan relevantes fueron las oportunidades de este informe para tu empresa?\n"
        texto += "\n".join(f"{t}: {u}" for _,t,_,_,_,u in enlaces)
        texto += "\nConfirma tu valoración y deja un comentario opcional."
    mensaje.set_content(texto)
    plantilla = plantilla or Path(__file__).parent/"templates"/"correo_oportunidades.html"
    if plantilla:
        instante = datetime.now(zona)
        valores = dict(cliente=cliente,cantidad=len(filas),busqueda="Compra Ágil",nombre_producto="Productos de tu perfil",
                       region=", ".join(sorted({nombre_region(f["region_codigo"]) for f in filas})),year=instante.year,
                       resumen_cantidad="oportunidad encontrada" if len(filas)==1 else "oportunidades encontradas")
        html = Path(plantilla).read_text(encoding="utf-8")
        html = re.sub(r"\{\{(\w+)\}\}",lambda m:escape(str(valores[m[1]])),html)
        encabezado = f'<strong style="color:#1d4c8c;">{folio}</strong> · {instante:%d-%m-%Y · %H:%M} (Chile)' if folio else f"Informe del {instante:%d-%m-%Y}"
        folio_html = f'<p style="margin:0 0 8px;color:#596471;font-size:12px;">{encabezado}</p>'
        tiene_folio = "<!-- folio -->" in html
        html = html.replace("<!-- folio -->",folio_html)
        detalle = [] if tiene_folio else [folio_html]
        for region, items in sorted(tarjetas.items(),key=lambda item:nombre_region(item[0])):
            detalle.append(f'<h3 style="color:#1d4c8c;background:#eef7fc;border-bottom:2px solid #1d4c8c;padding:7px 8px;font-size:16px;line-height:1.3;margin:20px 0 12px;break-after:avoid;page-break-after:avoid;">{mostrar(nombre_region(region))} · {len(items)} {"oportunidad" if len(items)==1 else "oportunidades"}</h3>')
            detalle.extend(items)
        html = html.replace("<!-- oportunidades -->", "".join(detalle))
        bloque = bloque_valoracion(enlaces)
        if "<!-- valoracion -->" in html:
            html = html.replace("<!-- valoracion -->",bloque)
        elif bloque:
            html = html.replace("</body>",bloque+"</body>")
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
