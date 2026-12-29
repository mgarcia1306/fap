"""Prepara el correo como archivo .eml, sin transporte SMTP."""
from email.message import EmailMessage
from collections import defaultdict
from datetime import datetime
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


def preparar_correo(cliente, filas, plantilla=None, *, numero_informe=None):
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
        resumen = (f'Coincidencia en {len(lineas)} de {len(fila["productos_solicitados"])} líneas. '
                   f'{mostrar(productos)}<br>Revisa en la ficha las condiciones para cotizar.<br>') if lineas else ""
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
        tarjetas[fila["region_codigo"]].append(
            f'<p class="faro-opportunity" style="margin:0 0 12px;padding:0 0 10px;border-bottom:1px solid #dce7ef;line-height:1.45;break-inside:avoid;page-break-inside:avoid;"><strong style="color:#000f31;">{mostrar(fila["titulo"])}</strong><br>{mostrar(fila["codigo"])} · '
            f'{mostrar(fila.get("organismo"))}<br>Monto: {mostrar(fila.get("monto"))} '
            f'{mostrar(fila.get("moneda"))}<br>Cierre en Chile: {mostrar(cierre)}<br>'
            f'Convocatoria: {mostrar(fila["convocatoria"])} · Participantes: '
            f'{mostrar(fila.get("proveedores_participantes"))}<br>'
            f'{resumen}{mostrar(ubicacion(fila))}<br>'
            f'<a href="{escape(link.hyperlink.target, quote=True)}" style="color:#1d4c8c;text-decoration:underline;">Abrir ficha en Mercado Público</a></p>'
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
    if numero_informe is not None and (type(numero_informe) is not int or numero_informe < 1):
        raise ValueError("Número de informe inválido")
    folio = f"Informe N.º {numero_informe:06d}" if numero_informe is not None else ""
    mensaje.set_content(f"{folio}\n{cliente}, adjuntamos {len(filas)} oportunidades." if folio else f"{cliente}, adjuntamos {len(filas)} oportunidades.")
    plantilla = plantilla or Path(__file__).parent/"templates"/"correo_oportunidades.html"
    if plantilla:
        valores = dict(cliente=cliente,cantidad=len(filas),busqueda="Compra Ágil",nombre_producto="Productos de tu perfil",
                       region=", ".join(sorted({str(f["region_codigo"]) for f in filas})))
        html = Path(plantilla).read_text(encoding="utf-8")
        html = re.sub(r"\{\{(\w+)\}\}",lambda m:escape(str(valores[m[1]])),html)
        encabezado = f'<strong style="color:#1d4c8c;">{folio}</strong> · {datetime.now(zona):%d-%m-%Y · %H:%M} (Chile)' if folio else f"Informe del {datetime.now(zona):%d-%m-%Y}"
        detalle = [f'<p style="margin:14px 0 10px;color:#596471;font-size:12px;">{encabezado}</p>']
        for region, items in sorted(tarjetas.items()):
            detalle.append(f'<h3 style="color:#000f31;font-size:16px;line-height:1.3;margin:14px 0 8px;break-after:avoid;page-break-after:avoid;">Región {mostrar(region)} · {len(items)} oportunidades</h3>')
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
