CREATE OR REPLACE VIEW public.faro_revision_retencion WITH (security_invoker=true) AS
 WITH historia AS (
         SELECT h.oportunidad_id,
            count(*) AS cambios,
            sum(pg_column_size(h.*)) AS bytes_historial,
            max(h.fecha_cambio_fuente) AS ultimo_en_fuente,
            max(h.detectado_at) AS ultima_deteccion,
            bool_or(((h.fecha_cambio_fuente IS NULL) OR (h.estado_nuevo IS NULL))) AS incompleta,
            bool_or(((h.datos_cambio #>> '{convocatoria,estado_convocatoria}'::text[]) = '2'::text)) AS hubo_segundo
           FROM cambios_oportunidad h
          GROUP BY h.oportunidad_id
        ), fichas AS (
         SELECT o.id,
            o.codigo,
            o.estado_codigo,
            o.fecha_cierre,
            o.fecha_ultimo_cambio,
            o.datos_originales,
            (o.datos_originales #>> '{convocatoria,estado_convocatoria}'::text[]) AS llamado,
            (o.datos_originales #>> '{orden_compra,id_orden_compra}'::text[]) AS id_oc,
            (o.datos_originales #>> '{fechas,fecha_publicacion}'::text[]) AS publicada_api,
            (o.datos_originales #>> '{fechas,fecha_cierre_segundo_llamado}'::text[]) AS cierre_segundo_api,
            h.cambios,
            h.hubo_segundo,
            h.incompleta,
            GREATEST(o.fecha_ultimo_cambio, h.ultimo_en_fuente, h.ultima_deteccion, o.detectada_at) AS ultimo_relevante,
            ((pg_column_size(o.*))::bigint + COALESCE(h.bytes_historial, (0)::bigint)) AS bytes_filas,
            (EXISTS ( SELECT
                   FROM faro_alertas a
                  WHERE (a.oportunidad_id = o.id))) AS con_alerta,
            (EXISTS ( SELECT
                   FROM faro_intentos_detalle i
                  WHERE (i.oportunidad_id = o.id))) AS con_reserva,
            (EXISTS ( SELECT
                   FROM oportunidades_detalle d
                  WHERE (d.oportunidad_id = o.id))) AS con_detalle
           FROM (oportunidades o
             LEFT JOIN historia h ON ((h.oportunidad_id = o.id)))
          WHERE (o.fuente = 'compra_agil_v2'::text)
        )
 SELECT id,
    codigo,
    estado_codigo,
    llamado,
    id_oc,
    fecha_cierre,
    ultimo_relevante,
    cambios,
    bytes_filas,
    con_alerta,
    con_reserva,
    con_detalle,
    hubo_segundo,
        CASE
            WHEN ((publicada_api IS NULL) OR (NOT pg_input_is_valid(publicada_api, 'timestamp'::text))) THEN 'publicacion_incierta'::text
            WHEN ((publicada_api)::timestamp without time zone < '2026-11-20 18:51:00'::timestamp without time zone) THEN 'anterior_al_piloto'::text
            WHEN (estado_codigo = 'publicada'::text) THEN 'publicada'::text
            WHEN (estado_codigo = 'cerrada'::text) THEN 'pendiente_resolucion'::text
            WHEN ((estado_codigo IS NULL) OR (estado_codigo <> ALL (ARRAY['proveedor_seleccionado'::text, 'desierta'::text, 'cancelada'::text]))) THEN 'estado_incierto'::text
            WHEN (con_alerta OR con_reserva OR con_detalle) THEN 'dependencia_comercial'::text
            WHEN ((cambios IS NULL) OR incompleta OR (fecha_ultimo_cambio IS NULL) OR ((datos_originales #>> '{estado,codigo}'::text[]) IS DISTINCT FROM estado_codigo) OR (llamado IS NULL) OR (llamado <> ALL (ARRAY['1'::text, '2'::text])) OR (hubo_segundo AND (llamado = '1'::text))) THEN 'historia_incierta'::text
            WHEN (ultimo_relevante > (now() - '14 days'::interval)) THEN 'en_retencion'::text
            WHEN ((estado_codigo = 'desierta'::text) AND (llamado = '1'::text)) THEN 'posible_segundo_llamado'::text
            WHEN estado_codigo='desierta' AND cierre_segundo_api IS NULL THEN 'cierre_incierto'::text
            WHEN estado_codigo<>'cancelada' AND ((fecha_cierre IS NULL) OR (fecha_cierre >= now())) THEN 'cierre_incierto'::text
            WHEN ((cierre_segundo_api IS NOT NULL) AND (NOT pg_input_is_valid(cierre_segundo_api, 'timestamp'::text))) THEN 'cierre_incierto'::text
            WHEN estado_codigo='desierta' AND (((cierre_segundo_api)::timestamp without time zone AT TIME ZONE 'America/Santiago'::text) >= now()) THEN 'posible_segundo_llamado'::text
            WHEN (( SELECT (((h.datos_cambio->>'sha256') = encode(sha256(convert_to(f.datos_originales::text,'UTF8')),'hex')) AND (h.estado_nuevo = f.estado_codigo) AND (h.fecha_cambio_fuente = f.fecha_ultimo_cambio))
               FROM cambios_oportunidad h
              WHERE (h.oportunidad_id = f.id)
              ORDER BY h.fecha_cambio_fuente DESC, h.id DESC
             LIMIT 1) IS NOT TRUE) THEN 'historia_incierta'::text
            ELSE 'verificar_en_origen'::text
        END AS decision
   FROM fichas f;
REVOKE ALL ON public.faro_revision_retencion FROM PUBLIC,anon,authenticated;
GRANT SELECT ON public.faro_revision_retencion TO service_role;
