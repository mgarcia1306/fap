with modelo as (
select (jsonb_populate_record(null::public.oportunidades,
'{"id":-911032,"fuente":"compra_agil_v2","codigo":"FARO-ENSAYO-RETENCION","estado_codigo":"desierta","fecha_ultimo_cambio":"2026-11-24T12:00:00Z","detectada_at":"2026-11-24T12:00:01Z","actualizada_at":"2026-11-24T12:00:01Z","monto":9007199254740993.12,"datos_originales":{"tipo":"ensayo","valor":9007199254740993.123456789}}')).*),
evento as (select (jsonb_populate_record(null::public.cambios_oportunidad,
'{"id":-911033,"oportunidad_id":-911032,"fecha_cambio_fuente":"2026-11-24T12:00:00Z","detectado_at":"2026-11-24T12:00:01Z","estado_nuevo":"desierta","huella_cambio":"ensayo","datos_cambio":{"tipo":"ensayo","valor":9007199254740993.123456789}}')).*)
 SELECT to_jsonb(modelo)::text AS ficha,jsonb_build_array(to_jsonb(evento))::text AS historial FROM modelo,evento;
