-- Meta fija por región. Un valor nulo señala una región desactivada.
ALTER TABLE public.sincronizaciones ADD COLUMN recuperar_hasta timestamptz;

-- Hasta una página por transacción. Se conserva el escritor y su cerrojo por código.
CREATE FUNCTION public.faro_guardar_seleccion(p_lote jsonb) RETURNS integer
LANGUAGE plpgsql SET search_path='' SET lock_timeout='4s' AS $$
DECLARE entrada jsonb; r jsonb; o public.oportunidades%rowtype;
  codigo_actual text; cambio timestamptz; cantidad integer:=0; id_guardado bigint;
BEGIN
  IF jsonb_typeof(p_lote) IS DISTINCT FROM 'array' OR jsonb_array_length(p_lote)>50 THEN
    RAISE EXCEPTION 'Lote de selección inválido';
  END IF;
  FOR entrada IN SELECT value FROM jsonb_array_elements(p_lote) ORDER BY value#>>'{registro,codigo}' LOOP
    r:=entrada->'registro';
    codigo_actual:=r->>'codigo';
    cambio:=(r->>'fecha_ultimo_cambio')::timestamptz;
    IF cambio IS NULL OR codigo_actual IS NULL OR codigo_actual IS DISTINCT FROM r#>>'{datos_originales,codigo}' THEN
      RAISE EXCEPTION 'Identidad comercial inválida';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:'||codigo_actual,0));
    SELECT * INTO o FROM public.oportunidades WHERE fuente='compra_agil_v2' AND codigo=codigo_actual;
    IF NOT FOUND THEN
      IF (entrada->>'alta')::boolean IS NOT TRUE OR (r->>'estado_codigo') IS DISTINCT FROM 'publicada'
        OR ((r->>'fecha_cierre')::timestamp > now() AT TIME ZONE 'America/Santiago') IS NOT TRUE
        OR EXISTS(SELECT FROM public.faro_control_archivado WHERE fuente='compra_agil_v2'
           AND codigo=codigo_actual AND ultimo_cambio>=cambio) THEN CONTINUE; END IF;
    ELSIF o.fecha_ultimo_cambio>cambio THEN CONTINUE;
    ELSIF o.fecha_ultimo_cambio=cambio THEN
      IF o.estado_codigo IS DISTINCT FROM 'publicada' AND r->>'estado_codigo'='publicada' THEN CONTINUE; END IF;
      IF o.estado_codigo='publicada' AND r->>'estado_codigo'='publicada' AND
         (o.region_codigo IS DISTINCT FROM (r->>'region_codigo')::int OR
          o.fecha_cierre IS DISTINCT FROM (r->>'fecha_cierre')::timestamptz OR
          o.datos_originales#>>'{convocatoria,estado_convocatoria}' IS DISTINCT FROM
             r#>>'{datos_originales,convocatoria,estado_convocatoria}') THEN
        r:=jsonb_set(r,'{estado_codigo}','"en_revision"');
      END IF;
      IF o.datos_originales=r->'datos_originales' AND o.estado_codigo IS NOT DISTINCT FROM r->>'estado_codigo' THEN CONTINUE; END IF;
    END IF;
    id_guardado:=public.faro_guardar_oportunidad(r,entrada->>'huella');
    IF id_guardado IS NULL THEN RAISE EXCEPTION 'Escritura sin confirmar'; END IF;
    cantidad:=cantidad+1;
  END LOOP;
  RETURN cantidad;
END $$;
REVOKE ALL ON FUNCTION public.faro_guardar_seleccion(jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_guardar_seleccion(jsonb) TO service_role;
