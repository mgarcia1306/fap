WITH filas AS (
SELECT 'oportunidades' tabla,id registro_id,to_jsonb(o) j FROM public.oportunidades o WHERE id=$1
UNION ALL SELECT 'cambios_oportunidad',id,to_jsonb(c) FROM public.cambios_oportunidad c WHERE oportunidad_id=$1
UNION ALL SELECT 'oportunidades_detalle',oportunidad_id,to_jsonb(d) FROM public.oportunidades_detalle d WHERE oportunidad_id=$1
), m AS (SELECT tabla,registro_id,sha256 FROM public.manifiesto_archivado WHERE lote_id=$2::uuid)
SELECT count(*) AS total,count(*) FILTER(WHERE m.sha256=encode(sha256(convert_to(f.j::text,'UTF8')),'hex')) AS validos,count(*) FILTER(WHERE m.registro_id IS NULL OR f.registro_id IS NULL) AS faltantes FROM filas f FULL JOIN m USING(tabla,registro_id);
