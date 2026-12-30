-- PROPOSICIÓN. Proyecto radar_faro exclusivamente. No aplicar sin comparar definiciones y aprobar pruebas.
BEGIN;
SET LOCAL search_path = public, pg_catalog;
ALTER TABLE public.oportunidades_detalle
 ADD COLUMN considera_requisitos_impacto_social_economico boolean,
 ADD COLUMN considera_requisitos_medioambientales boolean;
-- NULL significa desconocido: no generar avisos ni volver a consultar por estos campos.
CREATE OR REPLACE VIEW public.faro_candidatos WITH (security_invoker = true) AS
 WITH RECURSIVE estados(valor) AS (
         SELECT min(s.estado_codigo) AS min
           FROM oportunidades s
        UNION ALL
         SELECT ( SELECT min(s.estado_codigo) AS min
                   FROM oportunidades s
                  WHERE s.estado_codigo > e_1.valor) AS min
           FROM estados e_1
          WHERE e_1.valor IS NOT NULL
        )
 SELECT o.id,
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
               FROM cambios_oportunidad h
              WHERE h.oportunidad_id = o.id AND h.estado_nuevo = 'publicada'::text AND (h.datos_cambio #>> '{convocatoria,estado_convocatoria}'::text[]) = (o.datos_originales #>> '{convocatoria,estado_convocatoria}'::text[]) AND ((h.estado_anterior = ANY (ARRAY['cerrada'::text, 'desierta'::text, 'cancelada'::text, 'proveedor_seleccionado'::text])) OR h.estado_anterior = 'publicada'::text AND (EXISTS ( SELECT
                       FROM LATERAL ( SELECT p.datos_cambio AS datos
                               FROM cambios_oportunidad p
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
        END AS reapertura_id,
    d.considera_requisitos_impacto_social_economico,
    d.considera_requisitos_medioambientales
   FROM estados e
     JOIN oportunidades o ON o.estado_codigo = e.valor
     LEFT JOIN oportunidades_detalle d ON d.oportunidad_id = o.id AND d.huella_fuente = md5(o.datos_originales::text) AND d.fecha_cambio_fuente = o.fecha_ultimo_cambio
  WHERE o.fuente = 'compra_agil_v2'::text AND lower(btrim(e.valor)) = 'publicada'::text AND ((o.fecha_cierre AT TIME ZONE 'UTC'::text) AT TIME ZONE 'America/Santiago'::text) > now() AND ((o.datos_originales #>> '{convocatoria,estado_convocatoria}'::text[]) = ANY (ARRAY['1'::text, '2'::text])) AND NULLIF(o.datos_originales #>> '{fechas,fecha_cancelacion}'::text[], ''::text) IS NULL;
CREATE OR REPLACE FUNCTION public.faro_guardar_detalle(p_id bigint, p_version text, p_cambio timestamp with time zone, p_detalle jsonb)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
begin
 perform 1 from public.oportunidades where id=p_id and fecha_ultimo_cambio=p_cambio
 and md5(datos_originales::text)=p_version for share;
 if not found or not exists(select from public.faro_candidatos where id=p_id) then return false; end if;
 insert into public.oportunidades_detalle(oportunidad_id,descripcion,productos_solicitados,
 direccion_entrega,plazo_entrega_dias,id_orden_compra,documentos,fecha_consulta,fecha_cambio_fuente,huella_fuente,considera_requisitos_impacto_social_economico,considera_requisitos_medioambientales)
 select p_id,x.descripcion,x.productos_solicitados,x.direccion_entrega,x.plazo_entrega_dias,
 x.id_orden_compra,x.documentos,now(),p_cambio,p_version,x.considera_requisitos_impacto_social_economico,x.considera_requisitos_medioambientales
 from jsonb_to_record(p_detalle) as x(descripcion text,productos_solicitados jsonb,direccion_entrega text,
 plazo_entrega_dias integer,id_orden_compra bigint,documentos jsonb,considera_requisitos_impacto_social_economico boolean,considera_requisitos_medioambientales boolean)
 on conflict(oportunidad_id) do update set (descripcion,productos_solicitados,direccion_entrega,
 plazo_entrega_dias,id_orden_compra,documentos,fecha_consulta,fecha_cambio_fuente,huella_fuente,considera_requisitos_impacto_social_economico,considera_requisitos_medioambientales)=
 (excluded.descripcion,excluded.productos_solicitados,excluded.direccion_entrega,excluded.plazo_entrega_dias,
 excluded.id_orden_compra,excluded.documentos,excluded.fecha_consulta,excluded.fecha_cambio_fuente,excluded.huella_fuente,excluded.considera_requisitos_impacto_social_economico,excluded.considera_requisitos_medioambientales);
 return true;
end $function$
;
COMMIT;
