-- Destino exclusivo: proyecto FARO (clientes), no radar_faro.
-- No ejecutar en producción hasta probar en una instancia aislada.
begin;
create table public.faro_informes (
  mensaje_id text primary key check (length(mensaje_id) between 3 and 255),
  rut_cliente text not null references public.clientes(rut_empresa) on delete restrict,
  numero bigint not null check (numero > 0),
  lote_sha256 text not null check (lote_sha256 ~ '^[0-9a-f]{64}$'),
  cantidad integer not null check (cantidad > 0),
  plan text not null check (length(plan) > 0),
  estado text not null default 'reservado' check (estado in ('reservado','incierto','fallido','aceptado')),
  creado_at timestamptz not null default clock_timestamp(),
  aceptado_at timestamptz,
  unique (rut_cliente, numero),
  unique (rut_cliente, lote_sha256),
  check ((estado='aceptado') = (aceptado_at is not null))
);
create table public.faro_informe_intentos (
  intento_id uuid primary key,
  mensaje_id text not null references public.faro_informes(mensaje_id) on delete restrict,
  estado text not null default 'incierto' check (estado in ('incierto','fallido','aceptado')),
  iniciado_at timestamptz not null default clock_timestamp(),
  finalizado_at timestamptz,
  check ((estado='incierto') = (finalizado_at is null))
);
create index faro_informe_intentos_mensaje_idx on public.faro_informe_intentos(mensaje_id);
alter table public.faro_informes enable row level security;
alter table public.faro_informe_intentos enable row level security;
revoke all on public.faro_informes, public.faro_informe_intentos from public, anon, authenticated;
grant select, insert, update on public.faro_informes, public.faro_informe_intentos to service_role;

-- Cada cliente serializa únicamente la reserva de su próximo número.
-- El mismo Message-ID devuelve el mismo número, nunca cuenta otro informe.
create function public.faro_informe_reservar(p_cliente text,p_mensaje text,p_lote text,p_cantidad integer,p_plan text)
returns jsonb language plpgsql security invoker set search_path='' as $$
declare r public.faro_informes%rowtype; n bigint;
begin
  perform 1 from public.clientes where rut_empresa=p_cliente for no key update;
  if not found then raise exception 'Cliente inexistente'; end if;
  select * into r from public.faro_informes where mensaje_id=p_mensaje;
  if found then
    if (r.rut_cliente,r.lote_sha256,r.cantidad,r.plan) is distinct from (p_cliente,p_lote,p_cantidad,p_plan) then
      raise exception 'Identidad de informe incompatible';
    end if;
  else
    select coalesce(max(numero),0)+1 into n from public.faro_informes where rut_cliente=p_cliente;
    insert into public.faro_informes(mensaje_id,rut_cliente,numero,lote_sha256,cantidad,plan)
      values(p_mensaje,p_cliente,n,p_lote,p_cantidad,p_plan) returning * into r;
  end if;
  return jsonb_build_object('numero',r.numero,'estado',r.estado,'mensaje_id',r.mensaje_id);
end $$;

-- Una llamada repetida con el mismo intento NO autoriza otro envío.
-- Solo un fallo definitivo puede ser reintentado, explícitamente, con el mismo informe.
create function public.faro_informe_iniciar(p_mensaje text,p_intento uuid,p_reintento boolean default false)
returns boolean language plpgsql security invoker set search_path='' as $$
declare r public.faro_informes%rowtype;
begin
  select * into strict r from public.faro_informes where mensaje_id=p_mensaje for update;
  if exists(select 1 from public.faro_informe_intentos where intento_id=p_intento) then return false; end if;
  if r.estado <> 'reservado' and not (r.estado='fallido' and p_reintento is true) then return false; end if;
  insert into public.faro_informe_intentos(intento_id,mensaje_id) values(p_intento,p_mensaje);
  update public.faro_informes set estado='incierto' where mensaje_id=p_mensaje;
  return true;
end $$;

create function public.faro_informe_finalizar(p_mensaje text,p_intento uuid,p_estado text)
returns boolean language plpgsql security invoker set search_path='' as $$
declare r public.faro_informes%rowtype; i public.faro_informe_intentos%rowtype; t timestamptz:=clock_timestamp();
begin
  if p_estado is null or p_estado not in ('aceptado','fallido') then raise exception 'Estado inválido'; end if;
  select * into strict r from public.faro_informes where mensaje_id=p_mensaje for update;
  select * into strict i from public.faro_informe_intentos where intento_id=p_intento and mensaje_id=p_mensaje;
  if i.estado=p_estado then return true; end if;
  if i.estado <> 'incierto' or r.estado <> 'incierto' then raise exception 'Transición incompatible'; end if;
  update public.faro_informe_intentos set estado=p_estado,finalizado_at=t where intento_id=p_intento;
  update public.faro_informes set estado=p_estado,aceptado_at=case when p_estado='aceptado' then t end
    where mensaje_id=p_mensaje;
  return true;
end $$;
revoke all on function public.faro_informe_reservar(text,text,text,integer,text),
  public.faro_informe_iniciar(text,uuid,boolean),public.faro_informe_finalizar(text,uuid,text) from public,anon,authenticated;
grant execute on function public.faro_informe_reservar(text,text,text,integer,text),
  public.faro_informe_iniciar(text,uuid,boolean),public.faro_informe_finalizar(text,uuid,text) to service_role;
commit;
