-- $1 = oportunidad, $2 = lote. Verifica las filas tipadas actuales frente al
-- manifiesto de esa compra. Para una versión congelada usar faro_leer_version.
WITH filas AS (
  SELECT 'oportunidades' tabla,id registro_id,to_jsonb(o) j FROM public.oportunidades o WHERE id=$1
  UNION ALL SELECT 'cambios_oportunidad',id,to_jsonb(h) FROM public.cambios_oportunidad h WHERE oportunidad_id=$1
  UNION ALL SELECT 'oportunidades_detalle',oportunidad_id,to_jsonb(d) FROM public.oportunidades_detalle d WHERE oportunidad_id=$1
), manifiesto AS (
  SELECT m.tabla,m.registro_id,m.sha256
  FROM public.manifiesto_archivado m
  WHERE m.lote_id=$2 AND (
    m.oportunidad_id=$1 OR (m.oportunidad_id IS NULL AND
      (EXISTS (SELECT FROM filas f WHERE (f.tabla,f.registro_id)=(m.tabla,m.registro_id)) OR
       -- Las filas huérfanas sin pertenencia demostrable bloquean todo el lote legado.
       CASE m.tabla
         WHEN 'oportunidades' THEN NOT EXISTS (SELECT FROM public.oportunidades WHERE id=m.registro_id)
         WHEN 'cambios_oportunidad' THEN NOT EXISTS (SELECT FROM public.cambios_oportunidad WHERE id=m.registro_id)
         WHEN 'oportunidades_detalle' THEN NOT EXISTS (SELECT FROM public.oportunidades_detalle WHERE oportunidad_id=m.registro_id)
         ELSE true
       END)))
)
SELECT count(*) AS total,
       count(*) FILTER (WHERE m.sha256=encode(sha256(convert_to(f.j::text,'UTF8')),'hex')) AS validos,
       count(*) FILTER (WHERE m.registro_id IS NULL OR f.registro_id IS NULL) AS faltantes
FROM filas f FULL JOIN manifiesto m USING(tabla,registro_id);
