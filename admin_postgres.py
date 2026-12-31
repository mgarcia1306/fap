"""Fuente de lectura exclusiva de Render. No conoce claves REST ni permite SQL del cliente."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, date, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import re
from time import monotonic

from admin_faro import ALERT_COLUMNS, CLIENT_COLUMNS, summarize
from laboratorio_faro import COLUMNAS, fetch_snapshot

PROJECT_CLIENTES = "hgffemxgrfpmavwrijwf"
PROJECT_RADAR = "kqoxbbhazxlnqifzvfzh"
ROLE_CLIENTES = "faro_panel_clientes_ro"
ROLE_RADAR = "faro_panel_radar_ro"
POOLER = re.compile(r"(?:aws|gcp|azure)-[0-9]+-[a-z0-9]+(?:-[a-z0-9]+)*\.pooler\.supabase\.com")
PASSWORD = re.compile(r"[A-Za-z0-9_-]{43,128}")
CLIENT_CAP = 1000
ALERT_CAP = 10000
READ_BUDGET = 40
REPORT_PER_CLIENT = 20
REPORT_CAP = 1000

# Las proyecciones provienen de constantes del código, nunca de una petición.
CLIENT_SQL = f"SELECT {CLIENT_COLUMNS} FROM public.clientes ORDER BY rut_empresa ASC LIMIT %s"
ALERT_SQL = (f"SELECT {ALERT_COLUMNS} FROM public.faro_alertas "
             "WHERE creada_at >= %s "
             "ORDER BY creada_at DESC, cliente_id ASC, oportunidad_id ASC, convocatoria ASC, reapertura_id ASC LIMIT %s")
# Solo las dos columnas autorizadas. Una fila por valor, sin identificadores.
RATINGS_SQL = ("SELECT valor, count(valor) AS cantidad FROM public.faro_valoracion_informes "
               "WHERE valor IS NOT NULL AND respondida_at >= %s AND respondida_at <= %s GROUP BY valor ORDER BY valor")
# Historial de informes: sólo columnas necesarias; identificador interno para
# el JOIN, nunca se proyecta al navegador. No se consultan hashes ni tokens.
REPORT_COUNTS_SQL = """
 SELECT i.rut_cliente, count(*) AS total,
 count(*) FILTER (WHERE i.estado='aceptado') AS aceptados,
 count(*) FILTER (WHERE i.estado='aceptado' AND v.valor=1) AS insatisfechos,
 count(*) FILTER (WHERE i.estado='aceptado' AND v.valor=2) AS medios,
 count(*) FILTER (WHERE i.estado='aceptado' AND v.valor=3) AS satisfechos
 FROM public.faro_informes i
 LEFT JOIN public.faro_valoracion_informes v ON v.mensaje_id=i.mensaje_id
 WHERE i.rut_cliente = ANY(%s)
 GROUP BY i.rut_cliente
"""
REPORT_HISTORY_SQL = """
 WITH recent AS (
 SELECT i.rut_cliente, i.numero, i.cantidad, i.plan, i.estado,
 i.creado_at, i.aceptado_at, v.valor, v.comentario, v.respondida_at, v.actualizada_at,
 row_number() OVER (PARTITION BY i.rut_cliente ORDER BY i.numero DESC) AS rn
 FROM public.faro_informes i
 LEFT JOIN public.faro_valoracion_informes v ON v.mensaje_id=i.mensaje_id
 WHERE i.rut_cliente = ANY(%s)
 )
 SELECT rut_cliente, numero::text AS numero, cantidad, plan, estado,
 creado_at, aceptado_at, valor, comentario, respondida_at, actualizada_at
 FROM recent WHERE rn <= %s ORDER BY rn, rut_cliente LIMIT %s
"""

CANDIDATE_SQL = f"SELECT {COLUMNAS} FROM faro_panel.leer_candidatos(%s,%s) ORDER BY id ASC"
TAIL_SQL = "SELECT id FROM faro_panel.leer_candidatos(%s,%s) ORDER BY id ASC"


class SourceUnavailable(RuntimeError):
    """No se muestra al cliente el diagnóstico de libpq (puede incluir datos privados)."""


@dataclass(frozen=True)
class Database:
    host: str
    username: str
    role: str
    ca: str
    password: str = field(repr=False)

    @classmethod
    def from_settings(cls, settings, prefix, project, role):
        host = settings.get(prefix + "_HOST", "")
        password = settings.get(prefix + "_PASSWORD", "")
        ca = settings.get(prefix + "_CA", "")
        if host == f"db.{project}.supabase.co":
            username = role
        elif POOLER.fullmatch(host):
            username = f"{role}.{project}"
        else:
            raise SourceUnavailable("Host de base de datos no permitido")
        if not PASSWORD.fullmatch(password) or not ca or not Path(ca).is_file():
            raise SourceUnavailable("Configuración de fuente incompleta")
        return cls(host, username, role, ca, password)

    def connection_args(self):
        # Host de cada proyecto fijado por configuración controlada del servidor.
        # Nunca aceptar un DSN ni un usuario suministrado por el navegador.
        return dict(host=self.host, hostaddr="", port=5432, dbname="postgres",
                    user=self.username, password=self.password, sslmode="verify-full",
                    sslrootcert=self.ca, gssencmode="disable", connect_timeout=5, application_name="faro-admin-ro")


def connect_postgres(**kwargs):
    # Importar el controlador sólo si se solicita una conexión real.
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(**kwargs, row_factory=dict_row, autocommit=False)


def json_value(value):
    """Equivalencia con la representación REST, sin perder precisión de numeric."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise SourceUnavailable("Fecha sin zona")
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise SourceUnavailable("Monto no finito")
        return str(value)
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    return value


def _query(conn, sql, params, deadline):
    # Cada statement respeta el límite de 15 segundos del rol, y la lectura
    # completa tiene un presupuesto adicional. No hay reintentos implícitos.
    remaining = int((deadline - monotonic()) * 1000)
    if remaining <= 0:
        raise SourceUnavailable("Presupuesto de lectura agotado")
    conn.execute("SELECT pg_catalog.set_config('statement_timeout', %s, true)",
                 (str(min(15000, remaining)) + "ms",))
    rows = conn.execute(sql, params).fetchall()
    return [json_value(row) for row in rows]


class RestrictedPanel:
    def __init__(self, clientes, radar, *, connector=connect_postgres, valoraciones=False, historial=False):
        self.clientes = clientes
        self.radar = radar
        self.connector = connector
        self.valoraciones = valoraciones
        self.historial = historial

    @classmethod
    def from_settings(cls, settings, *, connector=connect_postgres):
        clientes = Database.from_settings(settings, "FARO_CLIENTES_DB", PROJECT_CLIENTES, ROLE_CLIENTES)
        radar = Database.from_settings(settings, "FARO_RADAR_DB", PROJECT_RADAR, ROLE_RADAR)
        if clientes.password == radar.password or settings.get("FARO_PROXY_SECRET") in (clientes.password, radar.password):
            raise SourceUnavailable("Las credenciales deben ser independientes")
        return cls(clientes, radar, connector=connector,
                   valoraciones=settings.get("FARO_PANEL_VALORACIONES_INFORMES") == "1",
                   historial=settings.get("FARO_PANEL_VALORACIONES_INFORMES") == "1")

    @contextmanager
    def _connection(self, db, table, deadline):
        # Una conexión por lectura, siempre cerrada por el context manager.
        # La transacción READ ONLY y RLS son controles adicionales al ACL real.
        if monotonic() >= deadline:
            raise SourceUnavailable("Presupuesto de lectura agotado")
        with self.connector(**db.connection_args()) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            conn.execute("SET LOCAL statement_timeout = '15s'")
            conn.execute("SET LOCAL lock_timeout = '2s'")
            conn.execute("SET LOCAL idle_in_transaction_session_timeout = '10s'")
            conn.execute("SET LOCAL search_path = pg_catalog")
            # Mercado Público etiqueta la hora de pared de Chile como UTC.
            # Normalizar zona evita desplazar ese contrato al leer timestamptz.
            conn.execute("SET LOCAL TIME ZONE 'UTC'")
            ident = conn.execute(
                "SELECT current_user::text AS current_role, session_user::text AS session_role, "
                "pg_catalog.current_setting('transaction_read_only') AS read_only, "
                "pg_catalog.row_security_active(%s::regclass) AS rls",
                (table,)).fetchone()
            if ident != {"current_role": db.role, "session_role": db.role,
                         "read_only": "on", "rls": True}:
                raise SourceUnavailable("Identidad efectiva o RLS no válida")
            yield conn

    def summary(self, now=None):
        now = now or datetime.now(timezone.utc)
        deadline = monotonic() + READ_BUDGET
        with self._connection(self.clientes, "public.clientes", deadline) as conn:
            clients = _query(conn, CLIENT_SQL, (CLIENT_CAP + 1,), deadline)
        with self._connection(self.radar, "public.faro_alertas", deadline) as conn:
            alerts = _query(conn, ALERT_SQL, (now - timedelta(days=30), ALERT_CAP + 1), deadline)
        # La valoración por oportunidad continúa deshabilitada. El semáforo de
        # informes es opcional y no compromete las otras lecturas si falta su
        # migración o el permiso. La conexión separada comprueba el RLS de su tabla.
        votos_informes = None
        if self.valoraciones:
            try:
                from admin_faro import resumen_valoraciones_informes
                with self._connection(self.clientes, "public.faro_valoracion_informes", deadline) as conn:
                    filas = _query(conn, RATINGS_SQL, (now-timedelta(days=30),now), deadline)
                    resumen_valoraciones_informes(filas)
                    votos_informes = filas
            except Exception:
                # No sustituir un fallo de permisos/conexión por ceros ni datos demo.
                votos_informes = None
        report_data = None
        if self.historial:
            try:
                ids = [c["rut_empresa"] for c in clients[:CLIENT_CAP]]
                with self._connection(self.clientes, "public.faro_informes", deadline) as conn:
                    if conn.execute("SELECT pg_catalog.row_security_active('public.faro_valoracion_informes'::regclass) AS rls").fetchone().get("rls") is not True:
                        raise SourceUnavailable("RLS de valoraciones no válida")
                    counts = _query(conn, REPORT_COUNTS_SQL, (ids,), deadline)
                    history = _query(conn, REPORT_HISTORY_SQL, (ids, REPORT_PER_CLIENT, REPORT_CAP), deadline)
                report_data = (counts, history)
            except Exception:
                report_data = None
        result = summarize(clients[:CLIENT_CAP], alerts[:ALERT_CAP], [], now,
                         limits={"clientes": len(clients) > CLIENT_CAP,
                                 "alertas": len(alerts) > ALERT_CAP,
                                 "valoraciones": False}, feedback_available=False, valoraciones_informes=votos_informes)
        if report_data is not None:
            from admin_faro import attach_report_history
            attach_report_history(result, clients[:CLIENT_CAP], *report_data)
        return result

    def snapshot(self):
        # Toda la paginación usa la misma transacción repeatable read; reutiliza
        # el paginador probado y su detector de límite/avance. Nunca consulta la vista.
        deadline = monotonic() + READ_BUDGET
        with self._connection(self.radar, "public.faro_alertas", deadline) as conn:
            def reader(url, key, table, params):
                # Los parámetros sólo los produce fetch_snapshot; comprobar su contrato.
                if table != "faro_candidatos" or params.get("order") != "id.asc":
                    raise SourceUnavailable("Consulta no permitida")
                last = params.get("id", "")
                limit = params.get("limit")
                if not re.fullmatch(r"gt\.[0-9]+", last) or type(limit) is not int or not 1 <= limit <= 200:
                    raise SourceUnavailable("Paginación inválida")
                projection = params.get("select")
                if projection == COLUMNAS:
                    sql = CANDIDATE_SQL
                elif projection == "id" and limit == 1:
                    sql = TAIL_SQL
                else:
                    raise SourceUnavailable("Proyección no permitida")
                return _query(conn, sql, (int(last[3:]), limit), deadline)
            return fetch_snapshot(reader, None, None)
