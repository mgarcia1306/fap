-- Registro mínimo: no contiene payloads ni datos comerciales.
CREATE TABLE IF NOT EXISTS public.faro_control_archivado (
 fuente text NOT NULL CHECK(fuente='compra_agil_v2'),
 codigo text NOT NULL CHECK(btrim(codigo)<>''),
 oportunidad_id bigint NOT NULL UNIQUE,
 ultimo_cambio timestamptz NOT NULL,
 huella_payload text NOT NULL CHECK(huella_payload ~ '^[0-9a-f]{64}$'),
 destino text NOT NULL CHECK(destino IN ('neon','descarte')),
 archivado_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(fuente,codigo)
);
ALTER TABLE public.faro_control_archivado ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.faro_control_archivado FROM public, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.faro_control_archivado TO service_role;

CREATE TABLE IF NOT EXISTS public.faro_reconciliacion_archivado (
 fuente text NOT NULL,
 codigo text NOT NULL,
 cambio timestamptz NOT NULL,
 huella text NOT NULL,
 registro jsonb NOT NULL,
 huella_entrada text NOT NULL,
 recibido_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(fuente,codigo,cambio,huella),
 FOREIGN KEY(fuente,codigo) REFERENCES public.faro_control_archivado(fuente,codigo)
);
ALTER TABLE public.faro_reconciliacion_archivado ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.faro_reconciliacion_archivado FROM public, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.faro_reconciliacion_archivado TO service_role;

CREATE OR REPLACE FUNCTION public.faro_guardar_oportunidad(p_registro jsonb, p_huella text)
 RETURNS bigint
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare
  actual public.oportunidades%rowtype;
  entrada public.oportunidades%rowtype;
  datos jsonb := p_registro->'datos_originales';
  codigo_entrada text := nullif(btrim(p_registro->>'codigo'), '');
  cambio timestamptz := (p_registro->>'fecha_ultimo_cambio')::timestamptz;
  control public.faro_control_archivado%rowtype;
  conocida boolean;
  id_actual bigint;
  previo text;
  huella text;
begin
  if codigo_entrada is null or (p_registro->>'fuente') is distinct from 'compra_agil_v2'
     or cambio is null or nullif(btrim(p_huella), '') is null
     or jsonb_typeof(datos) is distinct from 'object' or datos ? '_faro' then
    raise exception 'Registro FARO inválido';
  end if;

  -- Incluye el primer INSERT concurrente. Un reintento solo toma este cerrojo
  -- transaccional en memoria, sin INSERT especulativo ni bloqueo físico de fila.
  perform pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:' || codigo_entrada, 0));
  select o.* into actual from public.oportunidades o
  where o.fuente = 'compra_agil_v2' and o.codigo = codigo_entrada;
  id_actual := actual.id;
  if id_actual is null then
    select * into control from public.faro_control_archivado
    where fuente='compra_agil_v2' and codigo=codigo_entrada;
    if found then
      if (control.destino = 'descarte' and cambio < control.ultimo_cambio) or (cambio = control.ultimo_cambio and
         encode(sha256(convert_to(datos::text,'UTF8')),'hex') = control.huella_payload) then
        return control.oportunidad_id;
      end if;
      -- Conservar la modificación íntegra antes de permitir avanzar el cursor.
      insert into public.faro_reconciliacion_archivado(fuente,codigo,cambio,huella,registro,huella_entrada)
      values ('compra_agil_v2',codigo_entrada,cambio,
        encode(sha256(convert_to(datos::text,'UTF8')),'hex'),p_registro,p_huella)
      on conflict do nothing;
      return control.oportunidad_id;
    end if;
  end if;
  select exists (
    select from public.cambios_oportunidad h
    where h.oportunidad_id = id_actual and h.fecha_cambio_fuente = cambio
      and h.datos_cambio->>'sha256' = encode(sha256(convert_to(datos::text,'UTF8')),'hex')
  ) into conocida;

  -- Un reenvío de una variante anterior con la misma hora no revierte la ficha.
  if conocida and (actual.fecha_ultimo_cambio > cambio or
      (actual.fecha_ultimo_cambio = cambio and actual.datos_originales <> datos)) then
    return id_actual;
  end if;

  if actual.fecha_ultimo_cambio is null or cambio >= actual.fecha_ultimo_cambio then
    entrada := actual;
    entrada.fuente := 'compra_agil_v2';
    entrada.codigo := codigo_entrada;
    entrada.titulo := p_registro->>'titulo';
    entrada.descripcion := p_registro->>'descripcion';
    entrada.organismo := coalesce(datos#>>'{institucion,organismo_comprador}', p_registro->>'organismo');
    entrada.estado_codigo := p_registro->>'estado_codigo';
    entrada.estado_nombre := p_registro->>'estado_nombre';
    entrada.monto := coalesce(datos#>>'{montos,monto_disponible}', p_registro->>'monto')::numeric;
    entrada.region_codigo := (datos#>>'{institucion,region}')::integer;
    entrada.moneda := datos#>>'{montos,moneda}';
    entrada.fecha_publicacion := (p_registro->>'fecha_publicacion')::timestamptz;
    entrada.fecha_cierre := (p_registro->>'fecha_cierre')::timestamptz;
    entrada.fecha_ultimo_cambio := cambio;
    entrada.datos_originales := datos;

    if id_actual is null then
      insert into public.oportunidades
        (fuente,codigo,titulo,descripcion,organismo,estado_codigo,estado_nombre,monto,region_codigo,
         moneda,fecha_publicacion,fecha_cierre,fecha_ultimo_cambio,datos_originales)
      values
        (entrada.fuente,entrada.codigo,entrada.titulo,entrada.descripcion,entrada.organismo,
         entrada.estado_codigo,entrada.estado_nombre,entrada.monto,entrada.region_codigo,entrada.moneda,
         entrada.fecha_publicacion,entrada.fecha_cierre,cambio,datos)
      on conflict (fuente,codigo) do nothing returning id into id_actual;
      if not found then
        raise serialization_failure using message='Inserción concurrente de la ficha FARO';
      end if;
    elsif entrada is distinct from actual then
      update public.oportunidades set
        (titulo,descripcion,organismo,estado_codigo,estado_nombre,monto,region_codigo,moneda,
         fecha_publicacion,fecha_cierre,fecha_ultimo_cambio,datos_originales,actualizada_at) =
        (entrada.titulo,entrada.descripcion,entrada.organismo,entrada.estado_codigo,entrada.estado_nombre,
         entrada.monto,entrada.region_codigo,entrada.moneda,entrada.fecha_publicacion,entrada.fecha_cierre,
         cambio,datos,now())
      where id = id_actual and fecha_ultimo_cambio is not distinct from actual.fecha_ultimo_cambio
        and datos_originales = actual.datos_originales;
      if not found then
        raise serialization_failure using message='La ficha FARO cambió durante la escritura';
      end if;
    end if;
  end if;

  if conocida then
    return id_actual;
  end if;
  -- La huella del evento corresponde al JSON completo de origen.
  -- La marca binaria no depende de TimeZone. Un conflicto de hash inesperado falla
  -- visiblemente en la restricción UNIQUE y deja el cursor en su posición anterior.
  huella := p_huella;
  if exists (select from public.cambios_oportunidad h
             where h.oportunidad_id=id_actual and h.huella_cambio=p_huella) then
    huella := encode(sha256(timestamptz_send(cambio) || convert_to(datos::text, 'UTF8')), 'hex');
  end if;
  select h.estado_nuevo into previo from public.cambios_oportunidad h
  where h.oportunidad_id = id_actual and h.fecha_cambio_fuente <= cambio
  order by h.fecha_cambio_fuente desc, h.id desc limit 1;
  insert into public.cambios_oportunidad
    (oportunidad_id,fecha_cambio_fuente,estado_anterior,estado_nuevo,huella_cambio,datos_cambio)
  values (id_actual,cambio,previo,p_registro->>'estado_codigo',huella,public.faro_evento_compacto(datos));

  -- Un evento tardío modifica únicamente el enlace del sucesor inmediato.
  if actual.fecha_ultimo_cambio > cambio then
    update public.cambios_oportunidad h set estado_anterior = p_registro->>'estado_codigo'
    where h.id = (
      select s.id from public.cambios_oportunidad s
      where s.oportunidad_id = id_actual and s.fecha_cambio_fuente > cambio
      order by s.fecha_cambio_fuente, s.id limit 1
    ) and h.estado_anterior is distinct from (p_registro->>'estado_codigo');
  end if;
  return id_actual;
end
$function$;

REVOKE ALL ON FUNCTION public.faro_guardar_oportunidad(jsonb,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_guardar_oportunidad(jsonb,text) TO service_role;
