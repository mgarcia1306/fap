-- Recuperación de archivo Neon; requiere manifiesto validado por el operador.
CREATE OR REPLACE FUNCTION public.faro_reconciliar_archivado(p_codigo text,p_ficha jsonb,p_historial jsonb)
RETURNS bigint LANGUAGE plpgsql SET search_path TO '' AS $$
DECLARE c public.faro_control_archivado%rowtype;
 f public.oportunidades%rowtype;
 h public.cambios_oportunidad%rowtype;
 q record;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:'||p_codigo,0));
 SELECT * INTO STRICT c FROM public.faro_control_archivado WHERE fuente='compra_agil_v2' AND codigo=p_codigo FOR UPDATE;
 IF c.destino <> 'neon' OR NOT EXISTS (SELECT 1 FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo) THEN
  RAISE EXCEPTION 'Sin recuperación Neon pendiente';
 END IF;
 f := jsonb_populate_record(NULL::public.oportunidades,p_ficha);
 IF f.id IS DISTINCT FROM c.oportunidad_id OR f.codigo IS DISTINCT FROM c.codigo OR f.fuente IS DISTINCT FROM c.fuente OR f.fecha_ultimo_cambio IS DISTINCT FROM c.ultimo_cambio OR encode(sha256(convert_to(f.datos_originales::text,'UTF8')),'hex') IS DISTINCT FROM c.huella_payload THEN
  RAISE EXCEPTION 'Ficha no coincide con control';
 END IF;
 IF jsonb_typeof(p_historial) IS DISTINCT FROM 'array' OR jsonb_array_length(p_historial)=0 THEN RAISE EXCEPTION 'Historial ausente'; END IF;
 INSERT INTO public.oportunidades OVERRIDING SYSTEM VALUE SELECT (f).*;
 FOR h IN SELECT * FROM jsonb_populate_recordset(NULL::public.cambios_oportunidad,p_historial) LOOP
  IF h.oportunidad_id IS DISTINCT FROM f.id THEN RAISE EXCEPTION 'Historial ajeno'; END IF;
  INSERT INTO public.cambios_oportunidad OVERRIDING SYSTEM VALUE SELECT (h).*;
 END LOOP;
 FOR q IN SELECT * FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo ORDER BY cambio,recibido_at,huella LOOP
  IF public.faro_guardar_oportunidad(q.registro,q.huella_entrada) IS DISTINCT FROM f.id THEN RAISE EXCEPTION 'Identidad alterada'; END IF;
 END LOOP;
 DELETE FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
 DELETE FROM public.faro_control_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
 RETURN f.id;
END $$;
REVOKE ALL ON FUNCTION public.faro_reconciliar_archivado(text,jsonb,jsonb) FROM public,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_reconciliar_archivado(text,jsonb,jsonb) TO service_role;
