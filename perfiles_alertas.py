"""Lee una exportación privada de CLIENTES. Sólo conserva los campos de matching."""
import csv
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from matching_alertas import normalizar

CHILE = ZoneInfo("America/Santiago")
def proxima_entrega(plan, ahora):
    local = ahora.astimezone(CHILE)
    if plan == "premium":
        return local
    horas = {"prueba":[9], "pro":[9,17]}[plan]
    for dias in (0,1):
        for hora in horas:
            fecha = datetime.combine(local.date()+timedelta(days=dias),time(hora),CHILE)
            if fecha >= local:
                return fecha

def lista(valor):
    return [x.strip() for x in re.split("[,;|]",valor or "") if x.strip()]

def cargar_perfiles(ruta, hoy=None):
    with open(ruta, encoding="utf-8-sig", newline="") as archivo:
        return leer_perfiles(archivo,hoy)

def leer_perfiles(archivo,hoy=None):
    hoy = hoy or datetime.now(CHILE).date()
    perfiles = []
    lector = csv.DictReader(archivo)
    campos = set(lector.fieldnames or [])
    for alternativas in ({"ID","RUT"},{"ESTADO","ACTIVO"},{"PLAN","PLAN_ACTIVO"},
                         {"COMPRAS_AGILES"},{"REGION"},{"CODIGO_PRODUCTO","UNSPSC"}):
        if not campos.intersection(alternativas):
            raise ValueError("Falta columna CLIENTES: "+"/".join(sorted(alternativas)))
    for fila in lector:
        def valor(*campos):
            return next(((fila.get(c) or "").strip() for c in campos if (fila.get(c) or "").strip()),"")
        activos = {"true","si","activo","activa","1"}
        if any(normalizar(valor(c)) not in activos for c in ("ACTIVO","ESTADO","COMPRAS_AGILES") if c in fila):
            continue
        vigente = True
        for campo in ("FECHA_INICIO","FECHA_FIN"):
            if valor(campo):
                for formato in ("%Y-%m-%d","%d/%m/%Y","%d-%m-%Y"):
                    try:
                        fecha = datetime.strptime(valor(campo),formato).date()
                        break
                    except ValueError:
                        continue
                else:
                    raise ValueError("Fecha inválida en "+campo)
                if (campo=="FECHA_INICIO" and fecha>hoy) or (campo=="FECHA_FIN" and fecha<hoy):
                    vigente = False
        if not vigente:
            continue
        regiones = lista(normalizar(valor("REGION")))
        todas = regiones == ["todas"]
        if not todas and (not regiones or any(not x.isdigit() or not 1<=int(x)<=16 for x in regiones)):
            raise ValueError("REGION inválida")
        plan = normalizar(valor("PLAN","PLAN_ACTIVO"))
        if plan == "prueba gratuita":
            plan = "prueba"
        codigos = lista(valor("CODIGO_PRODUCTO","UNSPSC"))
        if not valor("RUT","ID") or plan not in ("prueba","pro","premium") or not codigos or any(
                not re.fullmatch(r"(?:[0-9]{2}){1,4}",x) for x in codigos):
            raise ValueError("Perfil comercial incompleto")
        perfiles.append(dict(id=valor("RUT","ID"),activo=True,plan=plan,regiones=[] if todas else
                             list(map(int,regiones)),unspsc=codigos,excluir=lista(valor("EXCLUIR"))))
    return perfiles

def perfiles_desde_sheets():
    """Google Sheets API v4, token OAuth privado con acceso de lectura."""
    import json
    import os
    from tempfile import TemporaryFile
    from urllib.request import Request,urlopen
    from urllib.parse import quote
    doc = quote(os.environ["FARO_SHEET_ID"],safe="")
    rango = quote("CLIENTES!A:ZZ",safe="")
    peticion = Request(f"https://sheets.googleapis.com/v4/spreadsheets/{doc}/values/{rango}",
                       headers={"Authorization":"Bearer "+os.environ["FARO_SHEETS_TOKEN"]})
    with urlopen(peticion,timeout=25) as respuesta:
        filas = json.load(respuesta).get("values") or []
    with TemporaryFile(mode="w+",encoding="utf-8",newline="") as copia:
        csv.writer(copia).writerows(filas)
        copia.seek(0)
        return leer_perfiles(copia)
