CREATE OR REPLACE FUNCTION public.faro_reconciliar_descarte(p_codigo text)
RETURNS bigint LANGUAGE plpgsql SET search_path TO '' AS $$
DECLARE c public.faro_control_archivado%rowtype; q record;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:'||p_codigo,0));
 SELECT * INTO STRICT c FROM public.faro_control_archivado WHERE fuente='compra_agil_v2' AND codigo=p_codigo FOR UPDATE;
 IF c.destino <> 'descarte' OR NOT EXISTS (SELECT 1 FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo AND registro->>'estado_codigo'='publicada' AND cambio>c.ultimo_cambio) THEN
 RAISE EXCEPTION 'Sin reapertura posterior confirmada en cola';
 END IF;
 INSERT INTO public.oportunidades(id,fuente,codigo,datos_originales,detectada_at,actualizada_at) OVERRIDING SYSTEM VALUE VALUES(c.oportunidad_id,c.fuente,c.codigo,'{}'::jsonb,now(),now());
 FOR q IN SELECT * FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo ORDER BY cambio,recibido_at,huella LOOP
 IF public.faro_guardar_oportunidad(q.registro,q.huella_entrada) IS DISTINCT FROM c.oportunidad_id THEN RAISE EXCEPTION 'Identidad alterada'; END IF;
 END LOOP;
 DELETE FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
 DELETE FROM public.faro_control_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
 RETURN c.oportunidad_id;
END $$;
REVOKE ALL ON FUNCTION public.faro_reconciliar_descarte(text) FROM public,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_reconciliar_descarte(text) TO service_role;
