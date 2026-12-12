-- Contrato común para entradas históricas, el monitor y la recuperación.
CREATE OR REPLACE FUNCTION public.faro_evento_compacto(datos jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE STRICT SET search_path='' AS $$
  SELECT CASE WHEN datos->>'_faro'='historial_v1'
        AND datos->>'sha256' ~ '^[0-9a-f]{64}$' THEN datos
    ELSE jsonb_strip_nulls(jsonb_build_object(
      '_faro','historial_v1','sha256',encode(sha256(convert_to(datos::text,'UTF8')),'hex'),
      'convocatoria',jsonb_build_object('estado_convocatoria',datos#>'{convocatoria,estado_convocatoria}'),
      'fechas',jsonb_build_object(
        'fecha_cierre',datos#>'{fechas,fecha_cierre}',
        'fecha_cierre_primer_llamado',datos#>'{fechas,fecha_cierre_primer_llamado}',
        'fecha_cierre_segundo_llamado',datos#>'{fechas,fecha_cierre_segundo_llamado}'),
      'montos',jsonb_build_object(
        'moneda',datos#>'{montos,moneda}',
        'monto_disponible',datos#>'{montos,monto_disponible}',
        'monto_disponible_clp',datos#>'{montos,monto_disponible_clp}')))
    END
$$;
REVOKE ALL ON FUNCTION public.faro_evento_compacto(jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_evento_compacto(jsonb) TO service_role;

-- Bloques comprimidos, sin repetir los campos textuales de las dos huellas.
-- Escritura exclusiva de postgres. La tabla operativa conserva su OID y secuencia.
CREATE SCHEMA faro_transicion;
REVOKE ALL ON SCHEMA faro_transicion FROM PUBLIC,anon,authenticated,service_role;
CREATE TABLE faro_transicion.bloques (
  primero bigint PRIMARY KEY, ultimo bigint NOT NULL,
  cantidad integer NOT NULL, filas jsonb NOT NULL, huellas bytea NOT NULL,
  CHECK (octet_length(huellas)=64*cantidad AND cantidad=jsonb_array_length(filas))
);
ALTER TABLE faro_transicion.bloques ALTER COLUMN huellas SET STORAGE EXTERNAL;
CREATE FUNCTION faro_transicion.copiar(p_bloques integer)
RETURNS bigint LANGUAGE plpgsql SET search_path='' SET timezone='UTC' AS $$
DECLARE desde bigint; hasta bigint;
BEGIN
  IF p_bloques IS NULL OR p_bloques NOT BETWEEN 1 AND 100 THEN RAISE EXCEPTION 'Lote fuera de rango'; END IF;
  LOCK TABLE faro_transicion.bloques IN EXCLUSIVE MODE;
  SELECT coalesce(max(ultimo),0) INTO desde FROM faro_transicion.bloques;
  FOR i IN 1..p_bloques LOOP
    IF pg_database_size(current_database()) > 494000000 THEN RAISE EXCEPTION 'Margen insuficiente para otro bloque'; END IF;
    WITH lote AS MATERIALIZED (
      SELECT h.*,public.faro_evento_compacto(h.datos_cambio) AS resumen
      FROM public.cambios_oportunidad h WHERE id>desde ORDER BY id LIMIT 500
    )
    INSERT INTO faro_transicion.bloques
    SELECT min(id),max(id),count(*),
      jsonb_agg(jsonb_build_array(id,oportunidad_id,fecha_cambio_fuente,detectado_at,
                                 estado_anterior,estado_nuevo,resumen-'sha256') ORDER BY id),
      string_agg(decode(huella_cambio,'hex')||decode(resumen->>'sha256','hex'),''::bytea ORDER BY id)
    FROM lote HAVING count(*)>0 RETURNING ultimo INTO hasta;
    EXIT WHEN NOT FOUND;
    desde:=hasta;
  END LOOP;
  RETURN desde;
END $$;

CREATE VIEW faro_transicion.eventos AS
WITH bloques AS MATERIALIZED (
  SELECT filas,substring(huellas from 1) AS firmas FROM faro_transicion.bloques
)
SELECT (v->>0)::bigint AS id, (v->>1)::bigint AS oportunidad_id,
       (v->>2)::timestamptz AS fecha_cambio_fuente, (v->>3)::timestamptz AS detectado_at,
       v->>4 AS estado_anterior,v->>5 AS estado_nuevo,
       encode(substring(firmas from (64*(pos-1)+1)::int for 32),'hex') AS huella_cambio,
       (v->6)||jsonb_build_object('sha256',encode(substring(firmas from (64*(pos-1)+33)::int for 32),'hex')) AS datos_cambio
FROM bloques CROSS JOIN LATERAL jsonb_array_elements(filas) WITH ORDINALITY AS fila(v,pos);
