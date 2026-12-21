-- Las fechas v2 almacenadas como UTC representan hora de pared chilena.
CREATE OR REPLACE VIEW public.oportunidades_clasificadas WITH (security_invoker=true) AS
 SELECT id,
    fuente,
    codigo,
    titulo,
    descripcion,
    organismo,
    region_codigo,
    estado_codigo,
    estado_nombre,
    monto,
    moneda,
    fecha_publicacion,
    fecha_cierre,
    fecha_ultimo_cambio,
    detectada_at,
    actualizada_at,
    clasificacion,
    horas_para_cierre,
    clasificacion = ANY (ARRAY['vigente'::text, 'por_cerrar'::text]) AS elegible_alerta,
    ciclo_vida
   FROM ( SELECT o.id,
            o.fuente,
            o.codigo,
            o.titulo,
            o.descripcion,
            o.organismo,
            o.region_codigo,
            o.estado_codigo,
            o.estado_nombre,
            o.monto,
            o.moneda,
            o.fecha_publicacion,
            o.fecha_cierre,
            o.fecha_ultimo_cambio,
            o.detectada_at,
            o.actualizada_at,
                CASE
                    WHEN lower(btrim(COALESCE(o.estado_codigo, ''::text))) = ANY (ARRAY['cerrada'::text, 'cancelada'::text, 'desierta'::text, 'proveedor_seleccionado'::text]) THEN 'finalizada'::text
                    WHEN o.fecha_cierre IS NOT NULL AND ((o.fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago') <= now() THEN 'finalizada'::text
                    WHEN o.fecha_cierre IS NULL THEN 'por_revisar'::text
                    WHEN lower(btrim(COALESCE(o.estado_codigo, ''::text))) <> 'publicada'::text THEN 'por_revisar'::text
                    WHEN ((o.fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago') <= (now() + '24:00:00'::interval) THEN 'por_cerrar'::text
                    ELSE 'vigente'::text
                END AS clasificacion,
                CASE
                    WHEN ((o.fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago') > now() THEN round(EXTRACT(epoch FROM ((o.fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago') - now()) / 3600::numeric, 2)
                    ELSE 0::numeric
                END AS horas_para_cierre,
                CASE
                    WHEN lower(btrim(COALESCE(o.estado_codigo, ''::text))) = 'cancelada'::text THEN 'cancelada'::text
                    WHEN lower(btrim(COALESCE(o.estado_codigo, ''::text))) = 'cerrada'::text THEN 'en_evaluacion'::text
                    WHEN lower(btrim(COALESCE(o.estado_codigo, ''::text))) = 'proveedor_seleccionado'::text THEN
                    CASE
                        WHEN (o.datos_originales #>> '{orden_compra,id_orden_compra}'::text[]) ~ '^[1-9][0-9]*$'::text THEN 'oc_informada'::text
                        ELSE 'seleccionada_oc_no_verificada'::text
                    END
                    WHEN lower(btrim(COALESCE(o.estado_codigo, ''::text))) = 'desierta'::text THEN
                    CASE
                        WHEN (o.datos_originales #>> '{convocatoria,estado_convocatoria}'::text[]) = '2'::text THEN 'desierta_segundo_llamado'::text
                        ELSE 'desierta_posible_reapertura'::text
                    END
                    WHEN lower(btrim(COALESCE(o.estado_codigo, ''::text))) = 'publicada'::text THEN
                    CASE
                        WHEN ((o.fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago') > now() THEN 'abierta'::text
                        WHEN ((o.fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago') <= now() THEN 'vencida_pendiente_estado'::text
                        ELSE 'por_revisar'::text
                    END
                    ELSE 'por_revisar'::text
                END AS ciclo_vida
           FROM oportunidades o
          WHERE o.fuente = 'compra_agil_v2'::text) clasificada;
-- Optimización: enumerar estados distintos mediante el índice existente, preservando la normalización.
CREATE OR REPLACE VIEW public.faro_candidatos WITH (security_invoker=true) AS
WITH RECURSIVE estados(valor) AS (SELECT min(s.estado_codigo) FROM public.oportunidades s UNION ALL SELECT (SELECT min(s.estado_codigo) FROM public.oportunidades s WHERE s.estado_codigo > e.valor) FROM estados e WHERE e.valor IS NOT NULL)  SELECT o.id,
    o.codigo,
    o.titulo,
    o.fecha_cierre,
    o.region_codigo,
    true AS elegible_alerta,
    o.fecha_ultimo_cambio,
    md5(o.datos_originales::text) AS version,
    o.datos_originales #>> '{convocatoria,estado_convocatoria}'::text[] AS convocatoria,
    d.productos_solicitados,
    d.descripcion,
    o.monto,
    o.moneda,
    o.organismo,
    o.fecha_publicacion,
    d.direccion_entrega,
        CASE
            WHEN d.oportunidad_id IS NULL THEN 0::bigint
            ELSE COALESCE(( SELECT h.id
               FROM public.cambios_oportunidad h
              WHERE h.oportunidad_id = o.id AND h.estado_nuevo = 'publicada'::text AND (h.datos_cambio #>> '{convocatoria,estado_convocatoria}'::text[]) = (o.datos_originales #>> '{convocatoria,estado_convocatoria}'::text[]) AND ((h.estado_anterior = ANY (ARRAY['cerrada'::text, 'desierta'::text, 'cancelada'::text, 'proveedor_seleccionado'::text])) OR h.estado_anterior = 'publicada'::text AND (EXISTS ( SELECT
                       FROM LATERAL ( SELECT p.datos_cambio AS datos
                               FROM public.cambios_oportunidad p
                              WHERE p.oportunidad_id = h.oportunidad_id AND ((ROW(p.fecha_cambio_fuente, p.id) < ROW(h.fecha_cambio_fuente, h.id)))
                              ORDER BY p.fecha_cambio_fuente DESC, p.id DESC
                             LIMIT 1) previo
                      WHERE
                            CASE
                                WHEN pg_input_is_valid(previo.datos #>> '{fechas,fecha_cierre}'::text[], 'timestamp'::text) AND pg_input_is_valid(h.datos_cambio #>> '{fechas,fecha_cierre}'::text[], 'timestamp'::text) THEN ((previo.datos #>> '{fechas,fecha_cierre}'::text[])::timestamp without time zone) <= (h.fecha_cambio_fuente AT TIME ZONE 'UTC'::text) AND ((h.datos_cambio #>> '{fechas,fecha_cierre}'::text[])::timestamp without time zone) > (h.fecha_cambio_fuente AT TIME ZONE 'UTC'::text)
                                ELSE false
                            END)))
              ORDER BY h.fecha_cambio_fuente DESC, h.id DESC
             LIMIT 1), 0::bigint)
        END AS reapertura_id
   FROM estados e JOIN public.oportunidades o ON o.estado_codigo=e.valor
     LEFT JOIN public.oportunidades_detalle d ON d.oportunidad_id = o.id AND d.huella_fuente = md5(o.datos_originales::text) AND d.fecha_cambio_fuente = o.fecha_ultimo_cambio
  WHERE o.fuente = 'compra_agil_v2' AND lower(btrim(e.valor)) = 'publicada' AND ((o.fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago') > now() AND ((o.datos_originales #>> '{convocatoria,estado_convocatoria}'::text[]) = ANY (ARRAY['1'::text, '2'::text])) AND NULLIF(o.datos_originales #>> '{fechas,fecha_cancelacion}'::text[], ''::text) IS NULL;
-- Se mantienen reservas de ambos llamados y se distingue una reapertura acreditada.
LOCK TABLE public.faro_alertas IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN IF (SELECT count(*) FROM public.faro_alertas)>100 THEN
  RAISE EXCEPTION 'Revisar volumen de alertas antes de modificar su clave'; END IF; END $$;
ALTER TABLE public.faro_alertas ADD COLUMN reapertura_id bigint NOT NULL DEFAULT 0;
UPDATE public.faro_alertas a SET reapertura_id=c.reapertura_id
 FROM public.faro_candidatos c JOIN public.cambios_oportunidad h ON h.id=c.reapertura_id
 WHERE a.oportunidad_id=c.id AND a.convocatoria::text=c.convocatoria AND h.detectado_at<=a.creada_at;
ALTER TABLE public.faro_alertas DROP CONSTRAINT faro_alertas_pkey,
 ADD PRIMARY KEY (cliente_id,oportunidad_id,convocatoria,reapertura_id);
CREATE OR REPLACE FUNCTION public.faro_encolar(p_cliente text, p_id bigint, p_llamado smallint, p_version text, p_plan text, p_fecha timestamp with time zone)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
begin
 insert into public.faro_alertas(cliente_id,oportunidad_id,convocatoria,plan,disponible_at,reapertura_id)
 select p_cliente,id,p_llamado,p_plan,p_fecha,reapertura_id from public.faro_candidatos
 where id=p_id and version=p_version and convocatoria=p_llamado::text and productos_solicitados is not null
 and ((fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago')>p_fecha on conflict do nothing;
 return found;
end $function$
;
REVOKE ALL ON public.faro_candidatos FROM PUBLIC,anon,authenticated;
GRANT SELECT ON public.faro_candidatos TO service_role;
REVOKE ALL ON FUNCTION public.faro_encolar(text,bigint,smallint,text,text,timestamptz) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_encolar(text,bigint,smallint,text,text,timestamptz) TO service_role;
