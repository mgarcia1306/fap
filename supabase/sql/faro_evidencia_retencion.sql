-- radar_faro. Instalar junto con las RPC en una transacción, antes del primer archivo.
ALTER TABLE public.faro_control_archivado
  ADD COLUMN lote_id uuid,
  ADD COLUMN huella_conjunto text,
  ADD COLUMN cantidad_cambios bigint,
  ADD CONSTRAINT evidencia_segun_destino CHECK (
    (destino = 'descarte' AND lote_id IS NULL AND huella_conjunto IS NULL AND cantidad_cambios IS NULL)
    OR (destino = 'neon' AND lote_id IS NOT NULL AND huella_conjunto IS NOT NULL
        AND huella_conjunto ~ '^[a-f0-9]{64}$' AND cantidad_cambios IS NOT NULL AND cantidad_cambios > 0)
  );

-- El orden de llegada antiguo no se puede reconstruir a partir de now() en empates.
LOCK TABLE public.faro_reconciliacion_archivado IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
  IF EXISTS (SELECT FROM public.faro_reconciliacion_archivado) THEN
    RAISE EXCEPTION 'Revisar la cola pendiente antes de introducir el orden de llegada';
  END IF;
END $$;
ALTER TABLE public.faro_reconciliacion_archivado
  ADD COLUMN orden bigint GENERATED ALWAYS AS IDENTITY;
GRANT USAGE ON SEQUENCE public.faro_reconciliacion_archivado_orden_seq TO service_role;

CREATE FUNCTION public.faro_huella_conjunto(ficha jsonb, historial jsonb)
RETURNS text LANGUAGE sql IMMUTABLE STRICT SET search_path TO '' AS $$
  SELECT encode(sha256(convert_to(jsonb_build_array(ficha,
    (SELECT jsonb_agg(evento ORDER BY (evento->>'id')::bigint)
     FROM jsonb_array_elements(historial) AS h(evento)))::text, 'UTF8')), 'hex')
$$;
REVOKE ALL ON FUNCTION public.faro_huella_conjunto(jsonb,jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.faro_huella_conjunto(jsonb,jsonb) TO service_role;

CREATE FUNCTION public.faro_pendientes_archivado(p_codigo text DEFAULT NULL, p_limite integer DEFAULT 1)
RETURNS TABLE(codigo text, oportunidad_id bigint, destino text, lote_id uuid)
LANGUAGE sql STABLE SET search_path TO '' AS $$
  SELECT c.codigo,c.oportunidad_id,c.destino,c.lote_id
  FROM public.faro_control_archivado c
  JOIN LATERAL (SELECT min(q.orden) AS primero
                FROM public.faro_reconciliacion_archivado q
                WHERE q.fuente=c.fuente AND q.codigo=c.codigo) cola ON cola.primero IS NOT NULL
  WHERE (p_codigo IS NULL OR c.codigo=p_codigo) AND p_limite BETWEEN 1 AND 10
  ORDER BY cola.primero LIMIT p_limite
$$;
REVOKE ALL ON FUNCTION public.faro_pendientes_archivado(text,integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.faro_pendientes_archivado(text,integer) TO service_role;
