"""Prueba integral reproducible con dos bases PostgreSQL efímeras y roles separados.

Desde la raíz: pip install pgserver 'psycopg[binary]' y ejecutar
python -m unittest discover -s pruebas. No lee credenciales reales.
"""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pgserver
import psycopg
from psycopg.conninfo import make_conninfo

from pruebas.ensayo_servicios import CODIGO, IDENT, LOTE, migracion_ensayo
from reconciliar_archivado import DestinoSQL, leer_version, procesar

SQL = Path(__file__).resolve().parents[1] / "supabase" / "sql"


class Puente(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.pg = pgserver.get_server(Path(cls.temp.name) / "datos")
        cls.addClassCleanup(cls.pg.cleanup)
        with psycopg.connect(cls.pg.get_uri(), autocommit=True) as db:
            for rol in ("anon", "authenticated", "service_role", "lector_neon"):
                db.execute(f"CREATE ROLE {rol}")
            db.execute("ALTER ROLE service_role BYPASSRLS")
            db.execute("CREATE DATABASE radar_prueba")
            db.execute("CREATE DATABASE historico_prueba")
        cls.s = cls.pg.get_uri(database="radar_prueba")
        cls.n = cls.pg.get_uri(database="historico_prueba")
        env = patch.dict(os.environ, {
            "SUPABASE_DATABASE_URL": make_conninfo(cls.s, options="-c role=service_role"),
            "NEON_DATABASE_URL": make_conninfo(cls.n, options="-c role=lector_neon"),
        })
        env.start()
        cls.addClassCleanup(env.stop)
        with psycopg.connect(cls.s) as db:
            db.execute("""
                CREATE TABLE oportunidades (
                  id bigint generated always as identity primary key, fuente text not null,
                  codigo text not null, titulo text, descripcion text, organismo text, region_codigo integer,
                  estado_codigo text, estado_nombre text, monto numeric(18,2), moneda text,
                  fecha_publicacion timestamptz, fecha_cierre timestamptz, fecha_ultimo_cambio timestamptz,
                  datos_originales jsonb not null default '{}', detectada_at timestamptz not null default now(),
                  actualizada_at timestamptz not null default now(), unique(fuente,codigo));
                CREATE TABLE cambios_oportunidad (
                  id bigint generated always as identity primary key,
                  oportunidad_id bigint not null references oportunidades(id) on delete cascade,
                  fecha_cambio_fuente timestamptz, detectado_at timestamptz not null default now(),
                  estado_anterior text, estado_nuevo text, huella_cambio text not null,
                  datos_cambio jsonb not null default '{}', unique(oportunidad_id,huella_cambio));
            """)
            for nombre in ("historial_compacto", "faro_control_archivado", "faro_evidencia_retencion",
                           "faro_reconciliar_archivado", "faro_reconciliar_descarte", "faro_impedir_alta_archivada"):
                db.execute((SQL / (nombre + ".sql")).read_text())
            db.execute((SQL / "proteccion_espacio.sql").read_text())
            db.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON oportunidades,cambios_oportunidad TO service_role")
            db.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO service_role")
        with psycopg.connect(cls.n) as db:
            db.execute("""
                CREATE TABLE lotes_archivado(id uuid primary key, estado text not null);
                CREATE TABLE manifiesto_archivado(lote_id uuid references lotes_archivado,
                  tabla text not null, registro_id bigint not null, sha256 text not null,
                  primary key(lote_id,tabla,registro_id));
            """)
            db.execute((SQL / "neon_versionar_manifiesto.sql").read_text())
            db.execute("GRANT EXECUTE ON FUNCTION faro_leer_version(uuid,bigint) TO lector_neon")
            db.execute("GRANT SELECT ON lotes_archivado,manifiesto_archivado TO lector_neon")

    def archivar_fixture(self, codigo, lote):
        with psycopg.connect(self.s) as db:
            db.execute("SET LOCAL TIME ZONE 'UTC'")
            ident = db.execute("""
                INSERT INTO oportunidades(fuente,codigo,estado_codigo,fecha_ultimo_cambio,monto,datos_originales)
                VALUES ('compra_agil_v2',%s,'desierta','2026-10-31 22:00:00-03',
                        9007199254740993.123456789,'{"monto":9007199254740993.123456789}')
                RETURNING id
            """, (codigo,)).fetchone()[0]
            db.execute("""
                INSERT INTO cambios_oportunidad(oportunidad_id,fecha_cambio_fuente,estado_nuevo,huella_cambio,datos_cambio)
                SELECT id,fecha_ultimo_cambio,'desierta','original',datos_originales FROM oportunidades WHERE id=%s
            """, (ident,))
            filas = db.execute("""
                SELECT 'oportunidades' tabla,id,to_jsonb(o)::text FROM oportunidades o WHERE id=%s
                UNION ALL SELECT 'cambios_oportunidad',id,to_jsonb(h)::text FROM cambios_oportunidad h WHERE oportunidad_id=%s ORDER BY tabla DESC,id
            """, (ident, ident)).fetchall()
            ficha, historia = filas[0][2], '[' + filas[1][2] + ']'
            db.execute("""
                INSERT INTO faro_control_archivado(fuente,codigo,oportunidad_id,ultimo_cambio,
                        huella_payload,destino,lote_id,huella_conjunto,cantidad_cambios)
                SELECT fuente,codigo,id,fecha_ultimo_cambio,encode(sha256(convert_to(datos_originales::text,'UTF8')),'hex'),
                       'neon',%s,public.faro_huella_conjunto(%s::jsonb,%s::jsonb),1 FROM oportunidades WHERE id=%s
            """, (lote, ficha, historia, ident))
            db.execute("DELETE FROM oportunidades WHERE id=%s", (ident,))
        with psycopg.connect(self.n) as db:
            db.execute("INSERT INTO lotes_archivado VALUES(%s,'verificado') ON CONFLICT DO NOTHING", (lote,))
            for tabla, registro, fila in filas:
                db.execute("""
                    INSERT INTO manifiesto_archivado(lote_id,tabla,registro_id,sha256,oportunidad_id,fila)
                    VALUES(%s,%s,%s,encode(sha256(convert_to(%s,'UTF8')),'hex'),%s,%s::jsonb)
                """, (lote, tabla, registro, fila, ident, fila))
        return ident

    def evento(self, codigo, estado, fecha, marca):
        with psycopg.connect(os.environ["SUPABASE_DATABASE_URL"]) as db:
            return db.execute("""
                SELECT faro_guardar_oportunidad(jsonb_build_object('codigo',%s::text,'fuente','compra_agil_v2',
                  'estado_codigo',%s::text,'fecha_ultimo_cambio',%s::text,
                  'datos_originales',jsonb_build_object('marca',%s::text)),%s)
            """, (codigo, estado, fecha, marca, marca)).fetchone()[0]

    def test_lote_version_rollback_concurrencia(self):
        dest, lote, anterior = DestinoSQL(), uuid4(), uuid4()
        ident = self.archivar_fixture("A", lote)
        self.archivar_fixture("B", lote)
        ficha, historia = leer_version(lote, ident)
        with psycopg.connect(self.n) as db:
            db.execute("INSERT INTO lotes_archivado VALUES(%s,'verificado')", (anterior,))
            db.execute("""
              INSERT INTO manifiesto_archivado(lote_id,tabla,registro_id,sha256,oportunidad_id,fila)
              SELECT %s,tabla,registro_id,encode(sha256(convert_to(j::text,'UTF8')),'hex'),oportunidad_id,j
              FROM manifiesto_archivado CROSS JOIN LATERAL (SELECT CASE tabla WHEN 'oportunidades'
                THEN fila||'{"titulo":"otra versión"}' ELSE fila END AS j) v WHERE lote_id=%s AND oportunidad_id=%s
            """,(anterior,lote,ident))
        self.assertNotEqual(leer_version(anterior, ident)[0], ficha)
        self.evento("A", "cerrada", "2026-10-30T14:00Z", "tardio")
        self.evento("A", "publicada", "2026-11-02T14:00Z", "primera")
        self.evento("A", "cerrada", "2026-11-02T14:00Z", "segunda")
        for version, archivo in [(anterior, (ficha, historia)), (lote,(ficha,'[]')),
                                  (lote,(ficha.replace('9007199254740993','9007199254740994'), historia))]:
            with self.assertRaises(psycopg.errors.RaiseException):
                dest.aplicar("A", version, archivo)
        with psycopg.connect(self.s) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM oportunidades WHERE codigo='A'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM faro_reconciliacion_archivado WHERE codigo='A'").fetchone()[0],3)
        # Colisión real de PK después de insertar la ficha: todo debe revertirse.
        with psycopg.connect(self.s) as db:
            ajena = db.execute("INSERT INTO oportunidades(fuente,codigo) VALUES('pruebas','ajena') RETURNING id").fetchone()[0]
            evento_id = db.execute("SELECT (%s::jsonb->0->>'id')::bigint", (historia,)).fetchone()[0]
            db.execute("""INSERT INTO cambios_oportunidad(id,oportunidad_id,huella_cambio)
                          OVERRIDING SYSTEM VALUE VALUES(%s,%s,'colision')""",(evento_id,ajena))
        with self.assertRaises(psycopg.errors.UniqueViolation):
            procesar(dest, "A")
        with psycopg.connect(self.s) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM oportunidades WHERE codigo='A'").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM faro_control_archivado WHERE codigo='A'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM faro_reconciliacion_archivado WHERE codigo='A'").fetchone()[0],3)
            db.execute("DELETE FROM oportunidades WHERE id=%s", (ajena,))
        with ThreadPoolExecutor(2) as pool:
            resultados = list(pool.map(lambda _: procesar(dest,"A"), range(2)))
        self.assertCountEqual(resultados, [[ident], []])
        with psycopg.connect(self.s) as db:
            self.assertEqual(db.execute("SELECT id,estado_codigo FROM oportunidades WHERE codigo='A'").fetchone(),(ident,'cerrada'))
            self.assertEqual(db.execute("SELECT estado_nuevo FROM cambios_oportunidad WHERE oportunidad_id=%s ORDER BY fecha_cambio_fuente,id",(ident,)).fetchall(),
                             [('cerrada',),('desierta',),('publicada',),('cerrada',)])
        self.assertEqual(procesar(dest,'A'), [])

    def test_descarte_correccion_reapertura(self):
        with psycopg.connect(self.s) as db:
            db.execute("""INSERT INTO faro_control_archivado(fuente,codigo,oportunidad_id,ultimo_cambio,huella_payload,destino)
                          VALUES('compra_agil_v2','C',123456,'2026-11-01T14:00Z',repeat('a',64),'descarte')""")
        self.evento('C','cancelada','2026-11-02T14:00Z','corrige')
        self.assertEqual(procesar(DestinoSQL(),'C'),[123456])
        with psycopg.connect(self.s) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM oportunidades WHERE codigo='C'").fetchone()[0],0)
        self.evento('C','publicada','2026-11-02T14:00Z','reabre')
        self.assertEqual(procesar(DestinoSQL(),'C'),[123456])
        with psycopg.connect(self.s) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM cambios_oportunidad WHERE oportunidad_id=123456").fetchone()[0],1)

    def test_ensayo_de_servicios_completamente_temporal(self):
        with psycopg.connect(self.s) as db:
            db.execute(migracion_ensayo())
            db.execute("SET LOCAL ROLE service_role")
            db.execute("SET LOCAL TIME ZONE 'UTC'")
            archivo = db.execute((Path(__file__).parent / "fixture_retencion.sql").read_text()).fetchone()
            for _ in range(2):
                ident, = db.execute("SELECT public.faro_ensayar_recuperacion(%s,%s,%s::jsonb,%s::jsonb)",
                                    (CODIGO, LOTE, *archivo)).fetchone()
                self.assertEqual(ident, IDENT)
            self.assertIsNone(db.execute("SELECT to_regclass('pg_temp.oportunidades')").fetchone()[0])
            self.assertEqual(db.execute("SELECT count(*) FROM public.oportunidades WHERE id=%s",(IDENT,)).fetchone()[0],0)

    def test_insercion_directa_de_ficha_archivada(self):
        self.archivar_fixture("DIRECTA", uuid4())
        with self.assertRaises(psycopg.errors.CheckViolation):
            with psycopg.connect(os.environ["SUPABASE_DATABASE_URL"]) as db:
                db.execute("INSERT INTO oportunidades(fuente,codigo) VALUES('compra_agil_v2','DIRECTA')")
        with psycopg.connect(self.s) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM oportunidades WHERE codigo='DIRECTA'").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM faro_control_archivado WHERE codigo='DIRECTA'").fetchone()[0],1)

    def test_eventos_compactos_e_idempotencia(self):
        for _ in range(2):
            ident = self.evento("COMPACTA","publicada","2026-11-02T14:00Z","primera")
        self.evento("COMPACTA","cerrada","2026-11-02T14:00Z","segunda")
        self.evento("COMPACTA","publicada","2026-11-02T14:00Z","primera")
        with psycopg.connect(self.s) as db:
            filas = db.execute("""
                SELECT estado_nuevo,datos_cambio->>'_faro',length(datos_cambio->>'sha256'),
                       datos_cambio ? 'marca' FROM cambios_oportunidad WHERE oportunidad_id=%s ORDER BY id
            """,(ident,)).fetchall()
            self.assertEqual(filas,[('publicada','historial_v1',64,False),('cerrada','historial_v1',64,False)])
            actual, = db.execute("SELECT datos_originales->>'marca' FROM oportunidades WHERE id=%s",(ident,)).fetchone()
            self.assertEqual(actual,'segunda')

    def test_permisos(self):
        with psycopg.connect(self.s) as db:
            for role in ("anon", "authenticated"):
                self.assertFalse(db.execute("SELECT has_function_privilege(%s,'public.faro_reconciliar_archivado(text,uuid,jsonb,jsonb)','EXECUTE')",(role,)).fetchone()[0])
