"""Coincidencia comercial pura: no envía correos ni consulta APIs."""
import re
import unicodedata
from functools import lru_cache

# Sólo se reutilizan transformaciones puras de cadenas cortas, no decisiones
# comerciales, perfiles, versiones ni resultados de entrega. RAM acotada:
# las descripciones largas se calculan sin conservarlas entre evaluaciones.
_MAX_CACHE_TEXTO = 512

def _normalizar_str(texto):
    return "".join(c for c in unicodedata.normalize("NFKD",texto.casefold()) if not unicodedata.combining(c))

_normalizar_cache = lru_cache(maxsize=2048)(_normalizar_str)

def normalizar(texto):
    texto = str(texto or "")
    if len(texto) <= _MAX_CACHE_TEXTO:
        return _normalizar_cache(texto)
    return _normalizar_str(texto)


@lru_cache(maxsize=4096)
def _codigo_coincide_cache(codigo, filtro):
    if not re.fullmatch(r"[0-9]{8}",codigo) or not re.fullmatch(r"[0-9]{2}(?:[0-9]{2}){0,3}",filtro):
        return False
    return codigo.startswith(filtro)

def codigo_coincide(codigo, filtro):
    codigo, filtro = str(codigo), str(filtro)
    if len(codigo)!=8 or len(filtro) not in (2,4,6,8):
        return False
    # Los prefijos explícitos representan segmento, familia, clase o producto.
    return _codigo_coincide_cache(codigo,filtro)

def _calcular_palabras(valor):
    # No convertir «gas» en «ga» ni buscar subcadenas dentro de otras palabras.
    return frozenset(w[:-1] if len(w)>4 and w.endswith(("as","os","es")) else w
            for w in re.findall(r"[a-z0-9]+", normalizar(valor))
            if w not in {"de","del","la","las","los","el","en","y","con","para"})


_palabras_cache = lru_cache(maxsize=2048)(_calcular_palabras)

def _tokens(valor):
    valor = str(valor or "")
    if len(valor) <= _MAX_CACHE_TEXTO:
        return _palabras_cache(valor)
    return _calcular_palabras(valor)


def palabras(valor):
    # Mantener el contrato público de conjunto mutable, sin compartirlo.
    return set(_tokens(valor))


def coincide(termino, texto):
    tokens = _tokens(termino)
    return bool(tokens) and tokens <= texto


def excluido(perfil, valores):
    for valor in valores:
        texto = normalizar(valor)
        for x in perfil.get("excluir",[]):
            clave = normalizar(x).strip()
            if clave and (clave in texto or coincide(x,_tokens(texto))):
                return True
    return False


def prioridad(perfil, fila):
    """-1 excluida, 0 sin señal suficiente, 1–4 prioridad de consulta."""
    from decimal import Decimal
    if not perfil.get("activo") or not fila.get("elegible_alerta"):
        return -1
    if perfil.get("regiones") and fila.get("region_codigo") not in perfil["regiones"]:
        return -1
    titulo = _tokens(fila.get("titulo"))
    if excluido(perfil,[fila.get("titulo")]):
        return -1
    if perfil.get("monto_min") or perfil.get("monto_max") is not None:
        if fila.get("monto") is None or fila.get("moneda") != "CLP":
            return -1
        monto = Decimal(str(fila["monto"]))
        if ((perfil.get("monto_min") and monto < Decimal(str(perfil["monto_min"]))) or
                (perfil.get("monto_max") is not None and monto > Decimal(str(perfil["monto_max"])))):
            return -1
    terminos = perfil.get("terminos",[])
    if any(coincide(t,titulo) for t in terminos):
        return 4
    if any(coincide(r,titulo) for r in perfil.get("rubros",[])):
        return 3
    if any(codigo_coincide(w,c) for w in titulo for c in perfil.get("unspsc",[])):
        return 3
    if any(_tokens(t) & titulo for t in terminos):
        return 2
    # Sinónimos y términos del catálogo sólo elevan la prioridad de consulta.
    # No modifican evaluar(), ni el criterio final de productos y categorías.
    if any(coincide(t,titulo) for t in perfil.get("senales_rubro",[])):
        return 1
    # Un código UNSPSC suele figurar sólo en el detalle.
    return int(bool(perfil.get("unspsc")))


def evaluar(perfil, oportunidad, detalle):
    if prioridad(perfil,oportunidad) < 0:
        return False
    productos = detalle.get("productos_solicitados") or []
    textos = [" ".join(str(p.get(k) or "") for k in
              ("nombre_producto","nombre","descripcion","especificaciones")) for p in productos]
    if excluido(perfil,[detalle.get("descripcion"),*textos]):
        return False
    lineas = [_tokens(t) for t in textos]
    # Cuando hay productos concretos, el rubro ordena la búsqueda sin ampliar el envío.
    filtros = perfil.get("codigos_producto",[])
    if not filtros and not perfil.get("terminos"):
        filtros = perfil.get("unspsc",[])
    categorias = perfil.get("categorias") or perfil.get("codigos_rubro",[])
    for p,linea in zip(productos,lineas):
        codigo = p.get("codigo_producto")
        if any(codigo_coincide(codigo,f) for f in filtros):
            return True
        # La categoría debe corresponder a la misma línea que el producto.
        if categorias and not any(codigo_coincide(codigo,f) for f in categorias):
            continue
        if any(coincide(t,linea) for t in perfil.get("terminos",[])):
            return True
    return False


def productos_coincidentes(perfil, fila):
    if not evaluar(perfil,fila,fila):
        return []
    return [p for p in fila["productos_solicitados"]
            if evaluar(perfil,fila,dict(fila,productos_solicitados=[p]))]


def clave_alerta(cliente_id, oportunidad_id, convocatoria):
    if convocatoria not in (1,2):
        raise ValueError("Convocatoria no verificada")
    return (str(cliente_id),int(oportunidad_id),convocatoria)
