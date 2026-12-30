-- Solo PostgreSQL efímero; sin credenciales ni datos productivos.
\set ON_ERROR_STOP on
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role BYPASSRLS;
CREATE TABLE public.oportunidades (
 id bigint PRIMARY KEY, fuente text NOT NULL, codigo text, titulo text,
 estado_codigo text, fecha_cierre timestamptz, region_codigo integer, fecha_ultimo_cambio timestamptz,
 datos_originales jsonb, monto numeric, moneda text, organismo text, fecha_publicacion timestamptz
);
CREATE TABLE public.oportunidades_detalle (
 oportunidad_id bigint PRIMARY KEY REFERENCES public.oportunidades(id), descripcion text, productos_solicitados jsonb,
 direccion_entrega text, plazo_entrega_dias integer, id_orden_compra bigint, documentos jsonb,
 fecha_consulta timestamptz, fecha_cambio_fuente timestamptz, huella_fuente text
);
CREATE TABLE public.cambios_oportunidad (
 id bigint PRIMARY KEY, oportunidad_id bigint, estado_nuevo text, estado_anterior text,
 fecha_cambio_fuente timestamptz, datos_cambio jsonb
);
ALTER TABLE public.oportunidades ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.oportunidades_detalle ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cambios_oportunidad ENABLE ROW LEVEL SECURITY;
GRANT SELECT,UPDATE ON public.oportunidades TO service_role;
GRANT SELECT,INSERT,UPDATE ON public.oportunidades_detalle TO service_role;
GRANT SELECT ON public.cambios_oportunidad TO service_role;

-- Contrato de vista/RPC leído en producción el 30-12-2026, exclusivamente estructura.
CREATE VIEW public.faro_candidatos WITH (security_invoker=true) AS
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
        END AS reapertura_id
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
 direccion_entrega,plazo_entrega_dias,id_orden_compra,documentos,fecha_consulta,fecha_cambio_fuente,huella_fuente)
 select p_id,x.descripcion,x.productos_solicitados,x.direccion_entrega,x.plazo_entrega_dias,
 x.id_orden_compra,x.documentos,now(),p_cambio,p_version
 from jsonb_to_record(p_detalle) as x(descripcion text,productos_solicitados jsonb,direccion_entrega text,
 plazo_entrega_dias integer,id_orden_compra bigint,documentos jsonb)
 on conflict(oportunidad_id) do update set (descripcion,productos_solicitados,direccion_entrega,
 plazo_entrega_dias,id_orden_compra,documentos,fecha_consulta,fecha_cambio_fuente,huella_fuente)=
 (excluded.descripcion,excluded.productos_solicitados,excluded.direccion_entrega,excluded.plazo_entrega_dias,
 excluded.id_orden_compra,excluded.documentos,excluded.fecha_consulta,excluded.fecha_cambio_fuente,excluded.huella_fuente);
 return true;
end $function$
;
REVOKE ALL ON public.faro_candidatos FROM PUBLIC,anon,authenticated;
GRANT SELECT ON public.faro_candidatos TO service_role;
REVOKE EXECUTE ON FUNCTION public.faro_guardar_detalle(bigint,text,timestamptz,jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_guardar_detalle(bigint,text,timestamptz,jsonb) TO service_role;

-- Casos ficticios: un detalle existente, un candidato nuevo, un cerrado.
INSERT INTO public.oportunidades(id,fuente,codigo,titulo,estado_codigo,fecha_cierre,region_codigo,fecha_ultimo_cambio,datos_originales,moneda)
 VALUES (1,'compra_agil_v2','DEMO-1','Demo histórico','publicada',now()+interval '7 days',5,now(),'{"convocatoria":{"estado_convocatoria":"1"}}','CLP'),
        (2,'compra_agil_v2','DEMO-2','Demo nuevo','publicada',now()+interval '7 days',13,now(),'{"convocatoria":{"estado_convocatoria":"2"}}','CLP'),
        (3,'compra_agil_v2','DEMO-3','Cerrado','cerrada',now()+interval '7 days',13,now(),'{"convocatoria":{"estado_convocatoria":"1"}}','CLP');
INSERT INTO public.oportunidades_detalle(oportunidad_id,productos_solicitados,fecha_cambio_fuente,huella_fuente)
 SELECT id,'[]'::jsonb,fecha_ultimo_cambio,md5(datos_originales::text) FROM public.oportunidades WHERE id=1;

\ir faro_requisitos_social_ambiental_propuesto.sql

DO $$
BEGIN
 ASSERT NOT has_table_privilege('anon','public.faro_candidatos','SELECT');
 ASSERT NOT has_table_privilege('authenticated','public.faro_candidatos','SELECT');
 ASSERT has_table_privilege('service_role','public.faro_candidatos','SELECT');
 ASSERT NOT has_function_privilege('anon','public.faro_guardar_detalle(bigint,text,timestamptz,jsonb)','EXECUTE');
 ASSERT (SELECT 'security_invoker=true'=ANY(reloptions) FROM pg_class WHERE oid='public.faro_candidatos'::regclass);
END $$;

SET ROLE service_role;
DO $$
DECLARE v text; t timestamptz; hist record; nuevo record;
BEGIN
 SELECT * INTO hist FROM public.faro_candidatos WHERE id=1;
 ASSERT hist.considera_requisitos_impacto_social_economico IS NULL;
 ASSERT hist.considera_requisitos_medioambientales IS NULL;
 ASSERT hist.reapertura_id=0;
 ASSERT (SELECT count(*)=2 FROM public.faro_candidatos);
 SELECT version,fecha_ultimo_cambio INTO v,t FROM public.faro_candidatos WHERE id=2;
 ASSERT public.faro_guardar_detalle(2,v,t,'{"descripcion":"Demo","productos_solicitados":[],"considera_requisitos_impacto_social_economico":true,"considera_requisitos_medioambientales":false}');
 SELECT * INTO nuevo FROM public.faro_candidatos WHERE id=2;
 ASSERT nuevo.considera_requisitos_impacto_social_economico IS TRUE;
 ASSERT nuevo.considera_requisitos_medioambientales IS FALSE;
 ASSERT nuevo.descripcion='Demo';
 ASSERT nuevo.convocatoria='2';
 ASSERT NOT public.faro_guardar_detalle(2,'version-incorrecta',t,'{"considera_requisitos_medioambientales":true}');
 ASSERT (SELECT considera_requisitos_medioambientales IS FALSE FROM public.faro_candidatos WHERE id=2);
 ASSERT public.faro_guardar_detalle(2,v,t,'{"productos_solicitados":[],"considera_requisitos_medioambientales":true}');
 ASSERT (SELECT considera_requisitos_impacto_social_economico IS NULL AND considera_requisitos_medioambientales IS TRUE FROM public.faro_candidatos WHERE id=2);
 ASSERT (SELECT count(*)=2 FROM public.oportunidades_detalle);
 SELECT md5(datos_originales::text),fecha_ultimo_cambio INTO v,t FROM public.oportunidades WHERE id=3;
 ASSERT NOT public.faro_guardar_detalle(3,v,t,'{"productos_solicitados":[]}');
END $$;
RESET ROLE;
SELECT 'REQUISITOS: OK (histórico NULL, flags, caché, versión, cierre, RLS y permisos)' AS resultado;
