"""Consumidor de la cola de retención. No elimina oportunidades operativas."""
import argparse
import json
import os
from urllib.request import Request, urlopen
from uuid import UUID

import psycopg

from monitor_supabase import Store

RADAR = "https://kqoxbbhazxlnqifzvfzh.supabase.co"


def leer_version(lote, ident):
    with psycopg.connect(os.environ["NEON_DATABASE_URL"], connect_timeout=10) as neon:
        neon.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        neon.execute("SET LOCAL TIME ZONE 'UTC'")
        fila = neon.execute("SELECT * FROM public.faro_leer_version(%s,%s)", (lote, ident)).fetchone()
    if fila is None:
        raise ValueError("Versión histórica ausente, incompleta o sin verificar")
    return fila


class DestinoSQL:
    def pendientes(self, codigo, limite):
        with psycopg.connect(os.environ["SUPABASE_DATABASE_URL"], connect_timeout=10) as db:
            return db.execute(
                "SELECT * FROM public.faro_pendientes_archivado(%s,%s)", (codigo, limite)
            ).fetchall()

    def aplicar(self, codigo, lote, archivo):
        with psycopg.connect(os.environ["SUPABASE_DATABASE_URL"], connect_timeout=10) as db:
            db.execute("SET LOCAL lock_timeout = '3s'")
            if archivo is None:
                return db.execute("SELECT public.faro_reconciliar_descarte(%s)", (codigo,)).fetchone()[0]
            ficha, historial = archivo
            return db.execute(
                "SELECT public.faro_reconciliar_archivado(%s,%s,%s::jsonb,%s::jsonb)",
                (codigo, lote, ficha, historial),
            ).fetchone()[0]


class DestinoREST:
    def __init__(self):
        if os.environ.get("SUPABASE_URL", "").rstrip("/") != RADAR:
            raise ValueError("Proyecto Supabase incorrecto")
        self.store = Store()

    def pendientes(self, codigo, limite):
        rows = self.store.request("rpc/faro_pendientes_archivado", "POST",
                                  data={"p_codigo": codigo, "p_limite": limite})
        return [(r["codigo"], r["oportunidad_id"], r["destino"], r["lote_id"]) for r in rows]

    def aplicar(self, codigo, lote, archivo):
        if archivo is None:
            return self.store.request("rpc/faro_reconciliar_descarte", "POST", data={"p_codigo": codigo})
        return self.enviar_archivo("faro_reconciliar_archivado", codigo, lote, archivo)

    def enviar_archivo(self, rpc, codigo, lote, archivo):
        # Conservar el texto JSONB de PostgreSQL, incluida la escala numérica.
        ficha, historial = archivo
        body = ('{"p_codigo":' + json.dumps(codigo) + ',"p_lote":' + json.dumps(str(lote))
                + ',"p_ficha":' + ficha + ',"p_historial":' + historial + '}')
        req = Request(self.store.url + "/rpc/" + rpc, method="POST",
                      headers=self.store.headers, data=body.encode("utf-8"))
        with urlopen(req, timeout=30) as response:
            return json.load(response)


def procesar(destino, codigo=None, lote=None, limite=1):
    if not 1 <= limite <= 10:
        raise ValueError("Límite fuera de 1 a 10 compras")
    procesadas = []
    for clave, ident, tipo, version in destino.pendientes(codigo, limite):
        if lote is not None and str(lote) != str(version):
            raise ValueError("El lote solicitado difiere del control")
        if tipo not in ("descarte", "neon"):
            raise ValueError("Destino desconocido")
        # Finaliza la lectura de Neon antes de tomar el cerrojo de Bestia 1.
        archivo = leer_version(version, ident) if tipo == "neon" else None
        resultado = destino.aplicar(clave, version, archivo)
        if resultado is not None:
            if resultado != ident:
                raise ValueError("Identidad inesperada")
            procesadas.append(resultado)
    return procesadas


def recuperar(codigo, lote):
    destino = DestinoSQL() if os.environ.get("SUPABASE_DATABASE_URL") else DestinoREST()
    resultados = procesar(destino, codigo, lote)
    return resultados[0] if resultados else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("codigo", nargs="?")
    parser.add_argument("lote", nargs="?", type=UUID)
    parser.add_argument("--consumir", type=int, metavar="LIMITE")
    args = parser.parse_args()
    if (args.codigo is None) == (args.consumir is None):
        parser.error("indica un código o --consumir LIMITE")
    try:
        destino = DestinoSQL() if os.environ.get("SUPABASE_DATABASE_URL") else DestinoREST()
        resultados = procesar(destino, args.codigo, args.lote, 1 if args.consumir is None else args.consumir)
        print(json.dumps({"procesadas": len(resultados)}))
    except Exception as error:
        raise SystemExit(f"Recuperación interrumpida ({type(error).__name__})") from None
