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


def preparar_correo(cliente, filas, plantilla=None):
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
        tarjetas[fila["region_codigo"]].append(
            f'<div class="faro-opportunity" style="margin:0 0 9px;padding:0 0 8px;border-bottom:1px solid #b9cbd9;line-height:1.38;break-inside:avoid;page-break-inside:avoid;">'
            f'<h4 style="font-size:15px;line-height:1.3;color:#000f31;margin:0 0 3px;">{mostrar(fila["titulo"])}</h4>'
            f'<div style="color:#46576b;margin:0 0 5px;font-size:12px;">{mostrar(fila["codigo"])} · {mostrar(fila.get("organismo"))}</div>'
            f'<div style="margin:0 0 3px;"><strong style="color:#000f31;">Monto:</strong> {mostrar(monto_formateado(fila.get("monto"),fila.get("moneda")))} &nbsp;·&nbsp; '
            f'<strong style="color:#000f31;">Cierre (Chile):</strong> {mostrar(cierre_texto)}</div>'
            f'<div style="margin:0 0 3px;"><strong>Convocatoria:</strong> {mostrar(fila["convocatoria"])} &nbsp;·&nbsp; '
            f'<strong>Participantes:</strong> {mostrar(fila.get("proveedores_participantes"))}</div>'
            f'{resumen}<div style="margin:3px 0 5px;"><strong>Entrega:</strong> {mostrar(ubicacion(fila,compacto=True))}</div>'
            f'<a href="{escape(link.hyperlink.target, quote=True)}" style="display:inline-block;color:#1d4c8c;text-decoration:underline;font-weight:bold;">Abrir ficha en Mercado Público</a></div>'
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
        valores = dict(cliente=cliente,cantidad=len(filas),busqueda="Compra Ágil",nombre_producto="Productos de tu perfil",
                       oportunidades="oportunidad encontrada" if len(filas)==1 else "oportunidades encontradas",
                       region=", ".join(REGIONES.get(r,f"Región {r}") for r in sorted(tarjetas)))
        html = Path(plantilla).read_text(encoding="utf-8")
        html = re.sub(r"\{\{(\w+)\}\}",lambda m:escape(str(valores[m[1]])),html)
        detalle = [f'<p style="margin:8px 0 9px;color:#596471;font-size:12px;">Informe del {datetime.now(zona):%d-%m-%Y}</p>']
        for region, items in sorted(tarjetas.items()):
            nombre_region = REGIONES.get(region,f"Región {region}")
            cantidad_region = "1 oportunidad" if len(items)==1 else f"{len(items)} oportunidades"
            detalle.append(f'<h3 style="color:#1d4c8c;background:#eef7fc;border-bottom:2px solid #1d4c8c;padding:5px 6px;font-size:14px;line-height:1.3;margin:11px 0 8px;break-after:avoid;page-break-after:avoid;">{mostrar(nombre_region)} · {cantidad_region}</h3>')
            detalle.extend(items)
        html = html.replace("<!-- oportunidades -->", "".join(detalle))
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
