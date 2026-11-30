create table public.oportunidades_detalle (
 oportunidad_id bigint primary key references public.oportunidades(id) on delete cascade,
 descripcion text,
 productos_solicitados jsonb not null default '[]'::jsonb check (jsonb_typeof(productos_solicitados)='array'),
 direccion_entrega text,
 plazo_entrega_dias integer,
 id_orden_compra bigint,
 documentos jsonb not null default '[]'::jsonb check (jsonb_typeof(documentos)='array'),
 fecha_consulta timestamptz not null default now(),
 fecha_cambio_fuente timestamptz not null,
 huella_fuente text not null
);
alter table public.oportunidades_detalle enable row level security;
revoke all on public.oportunidades_detalle from public, anon, authenticated;
grant select, insert, update, delete on public.oportunidades_detalle to service_role;
comment on table public.oportunidades_detalle is 'Cache selectiva del motor de alertas; no contiene cotizaciones ni contactos de proveedores.';
