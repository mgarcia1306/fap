"""Prepara el correo como archivo .eml, sin transporte SMTP."""
from email.message import EmailMessage
from html import escape
from io import BytesIO
from pathlib import Path
import re
from urllib.parse import quote

def preparar_correo(cliente, filas, plantilla=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment
    from openpyxl.worksheet.table import Table, TableStyleInfo
    if not filas:
        raise ValueError("Reporte vacío")
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Compras Ágiles"
    hoja.append(["Código","Título","Región","Cierre","Llamado","URL"])
    for fila in filas:
        hoja.append([fila["codigo"],fila["titulo"],fila["region_codigo"],str(fila["fecha_cierre"]),
                     int(fila["convocatoria"]),"Abrir ficha"])
        for celda in hoja[hoja.max_row]:
            if isinstance(celda.value,str):
                celda.data_type = "s"
            celda.alignment = Alignment(wrap_text=True,vertical="top")
        link = hoja.cell(hoja.max_row,6)
        link.hyperlink = "https://buscador.mercadopublico.cl/ficha?code="+quote(fila["codigo"],safe="")
        link.style = "Hyperlink"
        hoja.row_dimensions[hoja.max_row].height = 30
    for columna, ancho in zip("ABCDEF",(23,45,12,30,12,18)):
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
                       region=", ".join(sorted({str(f["region_codigo"]) for f in filas})))
        html = Path(plantilla).read_text(encoding="utf-8")
        html = re.sub(r"\{\{(\w+)\}\}",lambda m:escape(str(valores[m[1]])),html)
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
    from matching_alertas import evaluar
    from motor_alertas import candidatos
    candidatas = {f["id"]:f for f in candidatos(db, region, perfiles)}
    Path(destino).mkdir(exist_ok=True,parents=True,mode=0o700)
    total = 0
    for perfil in perfiles:
        filas = []
        offset = 0
        while True:
            pagina = db.request("faro_alertas",params={"select":"oportunidad_id,convocatoria",
                "cliente_id":"eq."+perfil["id"],"disponible_at":"lte."+ahora.isoformat(),
                "order":"oportunidad_id.asc,convocatoria.asc","limit":200,"offset":offset})
            for alerta in pagina:
                f = candidatas.get(alerta["oportunidad_id"])
                if f and f["convocatoria"]==str(alerta["convocatoria"]) and evaluar(perfil,f,f):
                    filas.append(f)
            if len(pagina)<200:
                break
            offset+=len(pagina)
        if filas:
            nombre = hashlib.sha256(perfil["id"].encode()).hexdigest()+".eml"
            mensaje = preparar_correo(perfil["id"],filas,plantilla)
            (Path(destino)/nombre).write_bytes(mensaje.as_bytes())
            total+=1
    return total
