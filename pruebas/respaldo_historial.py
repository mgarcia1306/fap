"""Respaldo privado previo a compactación. Cada objeto se relee y verifica."""
import gzip
import hashlib
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from monitor_supabase import Store

URL = "https://kqoxbbhazxlnqifzvfzh.supabase.co"
BUCKET = "faro-respaldo-historial"
CARPETA = "antes-compactacion-20261211"


def storage(path, method="GET", data=None, mime="application/json"):
    headers = dict(Store().headers)
    headers["Content-Type"] = mime
    req = Request(URL + "/storage/v1/" + path, data=data, method=method, headers=headers)
    with urlopen(req, timeout=60) as response:
        return response.read()


def guardar(nombre, contenido):
    ruta = f"object/{BUCKET}/{CARPETA}/{nombre}"
    try:
        previo = storage(ruta)
    except HTTPError as error:
        if error.code not in (400, 404):
            raise
        storage(ruta, "POST", contenido, "application/octet-stream")
        previo = storage(ruta)
    if previo != contenido:
        raise ValueError("El objeto privado difiere del origen")
    return hashlib.sha256(previo).hexdigest()


def respaldar():
    if os.environ.get("SUPABASE_URL") != URL:
        raise ValueError("Proyecto incorrecto")
    db = Store()
    if not any(b["id"] == BUCKET for b in json.loads(storage("bucket"))):
        storage("bucket", "POST", json.dumps({"id": BUCKET, "name": BUCKET, "public": False}).encode())
    if json.loads(storage("bucket/" + BUCKET))["public"] is not False:
        raise ValueError("El respaldo exige un bucket privado")
    ultimo = total = 0
    manifiesto = []
    raiz = hashlib.sha256()
    while True:
        filas = db.request("rpc/faro_exportar_historial", "POST", data={"p_desde": ultimo})
        if not filas:
            break
        bloque = bytearray()
        for entrada in filas:
            fila = entrada["fila"].encode("utf-8")
            ident = entrada["id"]
            if ident <= ultimo or json.loads(fila)["id"] != ident:
                raise ValueError("Identidad incorrecta")
            bloque.extend(fila + b"\n")
            raiz.update(hashlib.sha256(fila).digest())
            ultimo = ident
        nombre = f"{filas[0]['id']}-{ultimo}.jsonl.gz"
        sha = guardar(nombre, gzip.compress(bytes(bloque), compresslevel=4, mtime=0))
        manifiesto.append([nombre,len(filas),sha])
        total += len(filas)
        if total % 20000 == 0:
            print("Filas releídas",total,flush=True)
    if not total:
        raise ValueError("Historial vacío")
    resumen = dict(filas=total, ultimo=ultimo, sha256=raiz.hexdigest())
    guardar("manifiesto.json", json.dumps(dict(resumen,bloques=manifiesto)).encode())
    print(json.dumps(resumen))


if __name__ == "__main__":
    try:
        respaldar()
    except Exception as error:
        raise SystemExit(f"Respaldo interrumpido {type(error).__name__} {getattr(error,'code','')}") from None
