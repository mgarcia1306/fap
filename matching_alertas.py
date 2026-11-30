"""Coincidencia comercial pura: no envía correos ni consulta APIs."""
import re
import unicodedata

def normalizar(texto):
    return "".join(c for c in unicodedata.normalize("NFKD",str(texto or "").casefold()) if not unicodedata.combining(c))

def codigo_coincide(codigo, filtro):
    codigo, filtro = str(codigo), str(filtro)
    if not re.fullmatch(r"[0-9]{8}",codigo) or not re.fullmatch(r"[0-9]{2}(?:[0-9]{2}){0,3}",filtro):
        return False
    # Los prefijos explícitos representan segmento, familia, clase o producto.
    return codigo.startswith(filtro)

def evaluar(perfil, oportunidad, detalle):
    if not oportunidad.get("elegible_alerta"):
        return False
    regiones = perfil.get("regiones",[])
    if regiones and oportunidad.get("region_codigo") not in regiones:
        return False
    if not perfil.get("activo",False):
        return False
    productos = detalle.get("productos_solicitados") or []
    texto = normalizar(" ".join([str(oportunidad.get("titulo") or ""),str(detalle.get("descripcion") or "")]+[str(p.get(k) or "") for p in productos for k in ("nombre_producto","nombre","descripcion","especificaciones")]))
    if any(normalizar(x) in texto for x in perfil.get("excluir",[]) if str(x).strip()):
        return False
    if perfil.get("monto_min") or perfil.get("monto_max") is not None:
        from decimal import Decimal
        if oportunidad.get("monto") is None or oportunidad.get("moneda") != "CLP":
            return False
        monto = Decimal(str(oportunidad["monto"]))
        if (perfil.get("monto_min") and monto < Decimal(perfil["monto_min"])) or (
                perfil.get("monto_max") is not None and monto > Decimal(perfil["monto_max"])):
            return False
    if any(codigo_coincide(p.get("codigo_producto"),f) for p in productos for f in perfil.get("unspsc",[])):
        return True
    if perfil.get("terminos"):
        # El formulario actual también admite productos literales sin código.
        return any(re.search(r"(?<!\w)"+re.escape(normalizar(t))+r"(?!\w)",normalizar(p.get(k)))
                   for t in perfil.get("terminos",[]) for p in productos
                   for k in ("nombre","nombre_producto","descripcion","especificaciones"))
    return False

def clave_alerta(cliente_id, oportunidad_id, convocatoria):
    if convocatoria not in (1,2):
        raise ValueError("Convocatoria no verificada")
    return (str(cliente_id),int(oportunidad_id),convocatoria)
