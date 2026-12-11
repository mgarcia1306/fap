CREATE OR REPLACE FUNCTION public.faro_reconciliar_descarte(p_codigo text)
 RETURNS bigint
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
DECLARE c public.faro_control_archivado%rowtype; q record;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:'||p_codigo,0));
 SELECT * INTO c FROM public.faro_control_archivado WHERE fuente='compra_agil_v2' AND codigo=p_codigo FOR UPDATE;
 IF NOT FOUND OR NOT EXISTS (SELECT FROM public.faro_reconciliacion_archivado
                            WHERE fuente=c.fuente AND codigo=c.codigo) THEN
   RETURN NULL;
 END IF;
 IF c.destino <> 'descarte' THEN
   RAISE EXCEPTION 'El control ya no corresponde a la recuperación solicitada';
 END IF;
 -- Conservar el descarte sólo si cada evento nuevo acredita un estado definitivo.
 IF NOT EXISTS (SELECT FROM public.faro_reconciliacion_archivado e
                WHERE e.fuente=c.fuente AND e.codigo=c.codigo
                  AND e.cambio >= c.ultimo_cambio
                  AND NOT (CASE e.registro->>'estado_codigo' WHEN 'cancelada' THEN true WHEN 'desierta' THEN coalesce(e.registro#>>'{datos_originales,convocatoria,estado_convocatoria}'='2',false) AND CASE WHEN pg_input_is_valid(e.registro#>>'{datos_originales,fechas,fecha_cierre_segundo_llamado}','timestamp without time zone') THEN (e.registro#>>'{datos_originales,fechas,fecha_cierre_segundo_llamado}')::timestamp < now() AT TIME ZONE 'America/Santiago' ELSE false END WHEN 'proveedor_seleccionado' THEN coalesce(e.registro#>>'{datos_originales,orden_compra,id_orden_compra}' ~ '^[1-9][0-9]*$',false) AND CASE WHEN pg_input_is_valid(e.registro->>'fecha_cierre','timestamp with time zone') THEN (e.registro->>'fecha_cierre')::timestamptz < now()-interval '1 day' ELSE false END ELSE false END)) THEN
   SELECT * INTO q FROM public.faro_reconciliacion_archivado
     WHERE fuente=c.fuente AND codigo=c.codigo AND cambio>=c.ultimo_cambio
     ORDER BY cambio DESC,orden DESC LIMIT 1;
   IF FOUND THEN
     UPDATE public.faro_control_archivado SET ultimo_cambio=q.cambio,huella_payload=q.huella
       WHERE fuente=c.fuente AND codigo=c.codigo;
   END IF;
   DELETE FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
   RETURN c.oportunidad_id;
 END IF;
 INSERT INTO public.oportunidades(id,fuente,codigo,datos_originales,detectada_at,actualizada_at) OVERRIDING SYSTEM VALUE VALUES(c.oportunidad_id,c.fuente,c.codigo,'{}'::jsonb,now(),now());
 FOR q IN SELECT * FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo AND cambio>=c.ultimo_cambio ORDER BY cambio,orden LOOP
 IF public.faro_guardar_oportunidad(q.registro,q.huella_entrada) IS DISTINCT FROM c.oportunidad_id THEN RAISE EXCEPTION 'Identidad alterada'; END IF;
 END LOOP;
 DELETE FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
 DELETE FROM public.faro_control_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
 RETURN c.oportunidad_id;
END $function$;
REVOKE ALL ON FUNCTION public.faro_reconciliar_descarte(text) FROM public,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_reconciliar_descarte(text) TO service_role;
