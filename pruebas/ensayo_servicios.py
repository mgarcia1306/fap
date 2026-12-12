"""Construir la RPC de ensayo desde el SQL real y verificar Neon → PostgREST."""
import argparse
import json
import os
from pathlib import Path

SQL = Path(__file__).resolve().parents[1] / "supabase" / "sql"
LOTE = "abb0a1f2-66f3-4056-a48f-0b9f74e7a680"
CODIGO = "FARO-ENSAYO-RETENCION"
IDENT = -911032
HUELLA = "f4e10045e9648833d00ebb7c193399bbe3ccc02ccdc33ee13c21cc9b485963ec"
RAMA = "br-spring-night-b6ioig1e"


def migracion_ensayo():
    instrucciones = [
        "CREATE TEMP TABLE oportunidades (LIKE public.oportunidades INCLUDING ALL) ON COMMIT DROP",
        "CREATE TEMP TABLE cambios_oportunidad (LIKE public.cambios_oportunidad INCLUDING ALL) ON COMMIT DROP",
        "ALTER TABLE pg_temp.cambios_oportunidad ADD FOREIGN KEY(oportunidad_id) REFERENCES pg_temp.oportunidades(id) ON DELETE CASCADE",
    ]
    compactar = (SQL / "historial_compacto.sql").read_text(encoding="utf-8").split("-- Bloques comprimidos")[0]
    instrucciones.append(compactar.replace("public.", "pg_temp."))
    for nombre in ("faro_control_archivado", "faro_evidencia_retencion",
                   "faro_reconciliar_archivado", "faro_reconciliar_descarte"):
        sql = (SQL / (nombre + ".sql")).read_text(encoding="utf-8")
        instrucciones.append(sql.replace("public.", "pg_temp."))
    crear = "\n".join("EXECUTE $ddl_temporal$" + sql + "$ddl_temporal$;" for sql in instrucciones)
    return f"""
CREATE OR REPLACE FUNCTION public.faro_ensayar_recuperacion(p_codigo text,p_lote uuid,p_ficha jsonb,p_historial jsonb)
RETURNS bigint LANGUAGE plpgsql SECURITY INVOKER SET search_path TO '' SET timezone TO 'UTC' AS $rpc$
DECLARE recuperado bigint;
BEGIN
  IF p_lote IS DISTINCT FROM '{LOTE}'::uuid OR p_codigo IS DISTINCT FROM '{CODIGO}' OR
     encode(sha256(convert_to(jsonb_build_array(p_ficha,p_historial)::text,'UTF8')),'hex')
       IS DISTINCT FROM '{HUELLA}' THEN RAISE EXCEPTION 'El ensayo admite sólo su fixture'; END IF;
  IF to_regclass('pg_temp.oportunidades') IS NOT NULL OR to_regclass('pg_temp.faro_control_archivado') IS NOT NULL THEN
    RAISE EXCEPTION 'Sesión temporal ocupada';
  END IF;
  BEGIN
    {crear}
    INSERT INTO pg_temp.faro_control_archivado(fuente,codigo,oportunidad_id,ultimo_cambio,huella_payload,
                                        destino,lote_id,huella_conjunto,cantidad_cambios)
    VALUES('compra_agil_v2',p_codigo,{IDENT},(p_ficha->>'fecha_ultimo_cambio')::timestamptz,
      encode(sha256(convert_to((p_ficha->'datos_originales')::text,'UTF8')),'hex'),'neon',p_lote,'{HUELLA}',1);
    PERFORM pg_temp.faro_guardar_oportunidad(jsonb_build_object('fuente','compra_agil_v2','codigo',p_codigo,
      'estado_codigo','publicada','fecha_ultimo_cambio','2026-11-25T12:00:00Z',
      'datos_originales',jsonb_build_object('tipo','reapertura de ensayo')),'reapertura');
    recuperado := pg_temp.faro_reconciliar_archivado(p_codigo,p_lote,p_ficha,p_historial);
    IF recuperado IS DISTINCT FROM {IDENT}
       OR (SELECT count(*) FROM pg_temp.cambios_oportunidad WHERE oportunidad_id={IDENT}) <> 2
       OR NOT EXISTS (SELECT FROM pg_temp.oportunidades WHERE id={IDENT} AND estado_codigo='publicada')
       OR EXISTS (SELECT FROM pg_temp.faro_control_archivado)
       OR EXISTS (SELECT FROM pg_temp.faro_reconciliacion_archivado) THEN RAISE EXCEPTION 'Recuperación incompleta'; END IF;
    RAISE EXCEPTION USING ERRCODE='ZX031', MESSAGE='Revertir datos y objetos del ensayo';
  EXCEPTION WHEN SQLSTATE 'ZX031' THEN NULL;
  END;
  IF to_regclass('pg_temp.oportunidades') IS NOT NULL THEN RAISE EXCEPTION 'Ensayo persistido'; END IF;
  RETURN recuperado;
END $rpc$;
REVOKE ALL ON FUNCTION public.faro_ensayar_recuperacion(text,uuid,jsonb,jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_ensayar_recuperacion(text,uuid,jsonb,jsonb) TO service_role;
"""


def ejecutar():
    import psycopg
    from reconciliar_archivado import DestinoREST, leer_version

    with psycopg.connect(os.environ["NEON_DATABASE_URL"], connect_timeout=10) as db:
        rama, = db.execute("SELECT current_setting('neon.branch_id',true)").fetchone()
        if rama != RAMA:
            raise ValueError("Rama Neon de ensayo incorrecta")
    archivo = leer_version(LOTE, IDENT)
    destino = DestinoREST()
    if destino.enviar_archivo("faro_ensayar_recuperacion", CODIGO, LOTE, archivo) != IDENT:
        raise ValueError("La recuperación no devolvió la identidad esperada")
    print(json.dumps({"resultado": "restauracion_aislada_ok", "cambios_restaurados": 1, "eventos_nuevos": 1}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sql", action="store_true")
    args = parser.parse_args()
    if args.sql:
        print(migracion_ensayo())
    else:
        try:
            ejecutar()
        except Exception as error:
            raise SystemExit(f"Ensayo interrumpido ({type(error).__name__})") from None
