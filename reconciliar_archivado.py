"""Recuperación manual por lote verificado; no elimina oportunidades."""
import argparse
import os
from uuid import UUID
import psycopg

def recuperar(codigo, lote):
    with psycopg.connect(os.environ["NEON_DATABASE_URL"]) as n:
        with n.transaction():
            n.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            n.execute("SET LOCAL TIME ZONE 'UTC'")
            row = n.execute("""
                SELECT o.id, to_jsonb(o)::text,
                  (SELECT jsonb_agg(to_jsonb(h) ORDER BY h.id)::text
                   FROM public.cambios_oportunidad h WHERE h.oportunidad_id=o.id)
                FROM public.oportunidades o
                JOIN public.lotes_archivado l ON l.id=%s AND l.estado='verificado'
                JOIN public.manifiesto_archivado m ON m.lote_id=l.id
                  AND m.tabla='oportunidades' AND m.registro_id=o.id
                WHERE o.fuente='compra_agil_v2' AND o.codigo=%s
            """, (lote,codigo)).fetchone()
            if not row or not row[2]:
                raise ValueError("Archivo verificado inexistente")
            ident, ficha, historial = row
            counts = n.execute("""
                WITH f AS (
                  SELECT 'oportunidades' tabla,id registro_id,to_jsonb(o) j FROM public.oportunidades o WHERE id=%s
                  UNION ALL SELECT 'cambios_oportunidad',id,to_jsonb(h) FROM public.cambios_oportunidad h WHERE oportunidad_id=%s
                  UNION ALL SELECT 'oportunidades_detalle',oportunidad_id,to_jsonb(d) FROM public.oportunidades_detalle d WHERE oportunidad_id=%s
                ), m AS (SELECT tabla,registro_id,sha256 FROM public.manifiesto_archivado WHERE lote_id=%s)
                SELECT count(*),count(*) FILTER(WHERE m.sha256=encode(sha256(convert_to(f.j::text,'UTF8')),'hex')),
                  count(*) FILTER(WHERE coalesce(f.tabla,m.tabla)='oportunidades_detalle')
                FROM f FULL JOIN m USING(tabla,registro_id)
            """,(ident,ident,ident,lote)).fetchone()
            if counts[0] < 2 or counts[0] != counts[1] or counts[2]:
                raise ValueError("Manifiesto incompleto, alterado, multicompras o con detalles")
    with psycopg.connect(os.environ["SUPABASE_DATABASE_URL"]) as s:
        result=s.execute("SELECT public.faro_reconciliar_archivado(%s,%s::jsonb,%s::jsonb)",(codigo,ficha,historial)).fetchone()[0]
        if result != ident:
            raise ValueError("Identidad inesperada")
    return result

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("codigo")
    p.add_argument("lote",type=UUID)
    args=p.parse_args()
    print(recuperar(args.codigo,args.lote))
