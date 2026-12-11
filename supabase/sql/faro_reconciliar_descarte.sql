CREATE OR REPLACE FUNCTION public.faro_reconciliar_descarte(p_codigo text)
RETURNS bigint LANGUAGE plpgsql SET search_path TO '' AS $$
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
 -- Una corrección que sigue cancelada conserva sólo la última identidad y huella.
 IF NOT EXISTS (SELECT FROM public.faro_reconciliacion_archivado e
                WHERE e.fuente=c.fuente AND e.codigo=c.codigo
                  AND e.cambio >= c.ultimo_cambio
                  AND e.registro->>'estado_codigo' IS DISTINCT FROM 'cancelada') THEN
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
END $$;
REVOKE ALL ON FUNCTION public.faro_reconciliar_descarte(text) FROM public,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_reconciliar_descarte(text) TO service_role;
