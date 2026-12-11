-- Neon histórico. Un manifiesto legado conserva su SHA original hasta materializarlo.
ALTER TABLE public.manifiesto_archivado
  ADD COLUMN oportunidad_id bigint,
  ADD COLUMN fila jsonb,
  ADD CONSTRAINT snapshot_integro CHECK (
    (fila IS NULL AND oportunidad_id IS NULL) OR
    (fila IS NOT NULL AND oportunidad_id IS NOT NULL AND (
      jsonb_typeof(fila) = 'object' AND
      sha256 = encode(sha256(convert_to(fila::text, 'UTF8')), 'hex') AND
      CASE tabla
        WHEN 'oportunidades' THEN (fila->>'id')::bigint = registro_id
          AND registro_id = oportunidad_id AND fila->>'fuente' = 'compra_agil_v2'
        WHEN 'cambios_oportunidad' THEN (fila->>'id')::bigint = registro_id
          AND (fila->>'oportunidad_id')::bigint = oportunidad_id
        WHEN 'oportunidades_detalle' THEN (fila->>'oportunidad_id')::bigint = registro_id
          AND registro_id = oportunidad_id
        ELSE false
      END
    ) IS TRUE)
  );
CREATE INDEX manifiesto_archivado_por_compra
  ON public.manifiesto_archivado(lote_id, oportunidad_id, tabla, registro_id);

-- Congela una versión desde la misma captura de origen que suministra las huellas.
-- La transacción que prepara el lote debe adjuntar todas sus filas antes de verificarlo.
CREATE FUNCTION public.faro_preparar_fila(p_lote uuid, p_tabla text, p_id bigint,
  p_oportunidad bigint, p_fila jsonb, p_sha256 text)
RETURNS void LANGUAGE plpgsql SET search_path TO '' AS $$
DECLARE guardada public.manifiesto_archivado%rowtype;
BEGIN
  IF NOT EXISTS (SELECT FROM public.lotes_archivado WHERE id=p_lote AND estado='preparado' FOR UPDATE) THEN
    RAISE EXCEPTION 'Lote inexistente o cerrado';
  END IF;
  IF p_fila IS NULL OR p_oportunidad IS NULL OR
     encode(sha256(convert_to(p_fila::text,'UTF8')),'hex') IS DISTINCT FROM p_sha256 THEN
    RAISE EXCEPTION 'La fila difiere de la huella de origen';
  END IF;
  SELECT * INTO guardada FROM public.manifiesto_archivado
    WHERE lote_id=p_lote AND tabla=p_tabla AND registro_id=p_id FOR UPDATE;
  IF NOT FOUND THEN
    INSERT INTO public.manifiesto_archivado(lote_id,tabla,registro_id,sha256,oportunidad_id,fila)
      VALUES (p_lote,p_tabla,p_id,p_sha256,p_oportunidad,p_fila);
  ELSIF guardada.sha256 IS DISTINCT FROM p_sha256 THEN
    RAISE EXCEPTION 'La versión existente difiere del origen';
  ELSIF guardada.fila IS NULL THEN
    UPDATE public.manifiesto_archivado SET fila=p_fila,oportunidad_id=p_oportunidad
      WHERE lote_id=p_lote AND tabla=p_tabla AND registro_id=p_id;
  ELSIF guardada.fila IS DISTINCT FROM p_fila OR guardada.oportunidad_id IS DISTINCT FROM p_oportunidad THEN
    RAISE EXCEPTION 'Conflicto con la versión congelada';
  END IF;
END $$;
REVOKE ALL ON FUNCTION public.faro_preparar_fila(uuid,text,bigint,bigint,jsonb,text) FROM PUBLIC;

CREATE FUNCTION public.faro_leer_version(p_lote uuid, p_id bigint)
RETURNS TABLE(ficha text,historial text)
LANGUAGE sql STABLE SET search_path TO '' AS $$
WITH filas AS (
  SELECT m.* FROM public.manifiesto_archivado m
  JOIN public.lotes_archivado l ON l.id = m.lote_id
  WHERE l.id = p_lote AND l.estado = 'verificado' AND m.oportunidad_id = p_id
    AND NOT EXISTS (SELECT FROM public.manifiesto_archivado pendiente
                    WHERE pendiente.lote_id = l.id AND pendiente.fila IS NULL)
)
SELECT (jsonb_agg(fila) FILTER (WHERE tabla = 'oportunidades'))->>0 AS ficha,
       (jsonb_agg(fila ORDER BY registro_id)
          FILTER (WHERE tabla = 'cambios_oportunidad'))::text AS historial
FROM filas
HAVING count(*) FILTER (WHERE tabla = 'oportunidades') = 1
  AND count(*) FILTER (WHERE tabla = 'cambios_oportunidad') > 0
  AND count(*) FILTER (WHERE tabla NOT IN ('oportunidades', 'cambios_oportunidad')) = 0
  AND bool_and(sha256 = encode(sha256(convert_to(fila::text, 'UTF8')), 'hex'));
$$;
REVOKE ALL ON FUNCTION public.faro_leer_version(uuid,bigint) FROM PUBLIC;
