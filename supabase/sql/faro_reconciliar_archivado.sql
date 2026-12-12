CREATE OR REPLACE FUNCTION public.faro_reconciliar_archivado(p_codigo text, p_lote uuid, p_ficha jsonb, p_historial jsonb)
 RETURNS bigint
 LANGUAGE plpgsql
 SET search_path TO ''
 SET "TimeZone" TO 'UTC'
AS $function$
DECLARE c public.faro_control_archivado%rowtype;
 f public.oportunidades%rowtype;
 h public.cambios_oportunidad%rowtype;
 q record;
 raiz_compacta text;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:'||p_codigo,0));
 SELECT * INTO c FROM public.faro_control_archivado WHERE fuente='compra_agil_v2' AND codigo=p_codigo FOR UPDATE;
 IF NOT FOUND OR NOT EXISTS (SELECT FROM public.faro_reconciliacion_archivado
                            WHERE fuente=c.fuente AND codigo=c.codigo) THEN
   RETURN NULL;
 END IF;
 IF c.destino <> 'neon' OR c.lote_id IS DISTINCT FROM p_lote THEN
   RAISE EXCEPTION 'El control ya no corresponde a la recuperación solicitada';
 END IF;
 f := jsonb_populate_record(NULL::public.oportunidades,p_ficha);
 IF f.id IS DISTINCT FROM c.oportunidad_id OR f.codigo IS DISTINCT FROM c.codigo OR f.fuente IS DISTINCT FROM c.fuente OR f.fecha_ultimo_cambio IS DISTINCT FROM c.ultimo_cambio OR encode(sha256(convert_to(f.datos_originales::text,'UTF8')),'hex') IS DISTINCT FROM c.huella_payload THEN
  RAISE EXCEPTION 'Ficha no coincide con control';
 END IF;
 IF jsonb_typeof(p_historial) IS DISTINCT FROM 'array' OR jsonb_array_length(p_historial)=0 THEN RAISE EXCEPTION 'Historial ausente'; END IF;
 IF jsonb_array_length(p_historial) IS DISTINCT FROM c.cantidad_cambios OR
    public.faro_huella_conjunto(p_ficha,p_historial) IS DISTINCT FROM c.huella_conjunto THEN
  RAISE EXCEPTION 'El conjunto no coincide con la evidencia de origen';
 END IF;
 IF to_jsonb(f)::text IS DISTINCT FROM p_ficha::text THEN
   RAISE EXCEPTION 'La ficha no es representable exactamente en el esquema operativo';
 END IF;
 -- Relecturas tardías ya presentes en el respaldo no necesitan reactivar la ficha.
 IF NOT EXISTS (
    SELECT FROM public.faro_reconciliacion_archivado q0 WHERE q0.fuente=c.fuente AND q0.codigo=c.codigo
      AND NOT EXISTS (SELECT FROM jsonb_array_elements(p_historial) AS e(fila)
                      WHERE (fila->>'fecha_cambio_fuente')::timestamptz=q0.cambio
                        AND public.faro_evento_compacto(fila->'datos_cambio')->>'sha256'=q0.huella)
 ) THEN
    DELETE FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
    RETURN c.oportunidad_id;
 END IF;
 -- El control certifica la versión original. Releer la proyección almacenada
 -- después de restaurar, tanto para respaldos completos como compactos.
 SELECT public.faro_huella_conjunto(p_ficha,
   jsonb_agg(jsonb_set(e,'{datos_cambio}',public.faro_evento_compacto(e->'datos_cambio'))))
 INTO raiz_compacta FROM jsonb_array_elements(p_historial) AS t(e);
 INSERT INTO public.oportunidades OVERRIDING SYSTEM VALUE SELECT (f).*;
 FOR h IN SELECT * FROM jsonb_populate_recordset(NULL::public.cambios_oportunidad,p_historial) LOOP
  IF h.oportunidad_id IS DISTINCT FROM f.id THEN RAISE EXCEPTION 'Historial ajeno'; END IF;
  h.datos_cambio := public.faro_evento_compacto(h.datos_cambio);
  INSERT INTO public.cambios_oportunidad OVERRIDING SYSTEM VALUE SELECT (h).*;
 END LOOP;
 IF (SELECT public.faro_huella_conjunto(to_jsonb(o),
         (SELECT jsonb_agg(to_jsonb(h0) ORDER BY h0.id) FROM public.cambios_oportunidad h0
          WHERE h0.oportunidad_id=o.id))
     FROM public.oportunidades o WHERE o.id=f.id) IS DISTINCT FROM raiz_compacta THEN
   RAISE EXCEPTION 'Las filas restauradas difieren del origen';
 END IF;
 FOR q IN SELECT * FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo ORDER BY cambio,orden LOOP
  IF public.faro_guardar_oportunidad(q.registro,q.huella_entrada) IS DISTINCT FROM f.id THEN RAISE EXCEPTION 'Identidad alterada'; END IF;
 END LOOP;
 DELETE FROM public.faro_reconciliacion_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
 DELETE FROM public.faro_control_archivado WHERE fuente=c.fuente AND codigo=c.codigo;
 RETURN f.id;
END $function$;

REVOKE ALL ON FUNCTION public.faro_reconciliar_archivado(text,uuid,jsonb,jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_reconciliar_archivado(text,uuid,jsonb,jsonb) TO service_role;
