from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from admin_faro import CLIENT_COLUMNS
from admin_postgres import (Database, RestrictedPanel, SourceUnavailable, PROJECT_CLIENTES,
                            PROJECT_RADAR, ROLE_CLIENTES, ROLE_RADAR, CLIENT_SQL, ALERT_SQL,
                            CANDIDATE_SQL, TAIL_SQL, RATINGS_SQL, REPORT_COUNTS_SQL, REPORT_HISTORY_SQL, json_value)
from laboratorio_faro import demo_rows

NOW = datetime(2026, 12, 19, 0, tzinfo=timezone.utc)


class TestPostgres(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        ca = Path(self.temp.name) / "ca.pem"
        ca.write_text("Ficticio en pruebas unitarias")
        self.settings = dict(
            FARO_CLIENTES_DB_HOST="aws-0-us-east-1.pooler.supabase.com",
            FARO_RADAR_DB_HOST=f"db.{PROJECT_RADAR}.supabase.co",
            FARO_CLIENTES_DB_PASSWORD="C" * 48, FARO_RADAR_DB_PASSWORD="R" * 48,
            FARO_CLIENTES_DB_CA=str(ca), FARO_RADAR_DB_CA=str(ca))
        self.connector = Mock()
        self.panel = RestrictedPanel.from_settings(self.settings, connector=self.connector)

    def connection(self, role, reads):
        conn = Mock()
        conn.__enter__ = Mock(return_value=conn)
        conn.__exit__ = Mock(return_value=False)
        cursor = Mock()
        cursor.fetchone.return_value = dict(current_role=role, session_role=role, read_only="on", rls=True)
        def execute(sql, params=()):
            if sql in reads:
                out = Mock()
                rows = reads[sql](params) if callable(reads[sql]) else reads[sql]
                out.fetchall.return_value = rows
                return out
            return cursor
        conn.execute.side_effect = execute
        return conn, cursor

    def test_only_pinned_roles_and_tls(self):
        c, r = self.panel.clientes, self.panel.radar
        self.assertEqual(c.username, ROLE_CLIENTES + "." + PROJECT_CLIENTES)
        self.assertEqual(r.username, ROLE_RADAR)
        self.assertNotIn(self.settings["FARO_CLIENTES_DB_PASSWORD"], repr(c))
        for db in (c, r):
            self.assertEqual(db.connection_args()["sslmode"], "verify-full")
            self.assertEqual(db.connection_args()["port"], 5432)
            self.assertEqual(db.connection_args()["dbname"], "postgres")
        self.connector.assert_not_called()

    def test_bad_configuration(self):
        invalid = [
            dict(FARO_CLIENTES_DB_HOST=f"db.{PROJECT_RADAR}.supabase.co"),
            dict(FARO_CLIENTES_DB_HOST="aws-0-us-east-1.pooler.supabase.com.evil.invalid"),
            dict(FARO_CLIENTES_DB_HOST="postgresql://postgres@evil.invalid"),
            dict(FARO_RADAR_DB_HOST="127.0.0.1"),
            dict(FARO_CLIENTES_DB_PASSWORD=""),
            dict(FARO_RADAR_DB_PASSWORD="C" * 48),
            dict(FARO_CLIENTES_DB_CA="missing"),
            dict(FARO_PROXY_SECRET="R" * 48),
        ]
        for change in invalid:
            with self.subTest(change=list(change)), self.assertRaises(SourceUnavailable):
                RestrictedPanel.from_settings(dict(self.settings, **change), connector=self.connector)
        self.connector.assert_not_called()

    def test_summary_rows_converted_and_caps(self):
        client = {k: None for k in CLIENT_COLUMNS.split(",")}
        client.update(rut_empresa="FICTICIO", nombre_empresa="Demo", correo="test@example.invalid",
                      estado="activo", plan="premium", fecha_inicio=NOW,
                      horarios_entrega=[time(9, 30)], region_empresa=14)
        c, _ = self.connection(ROLE_CLIENTES, {CLIENT_SQL: [client] * 3})
        a, _ = self.connection(ROLE_RADAR, {ALERT_SQL: [
            dict(cliente_id="FICTICIO", estado_entrega="aceptada", resultado_at=NOW)] * 3})
        self.connector.side_effect = [c, a]
        with patch("admin_postgres.CLIENT_CAP", 2), patch("admin_postgres.ALERT_CAP", 2):
            summary = self.panel.summary(NOW)
        self.assertFalse(summary["demo"])
        self.assertFalse(summary["valoraciones"]["disponible"])
        self.assertTrue(summary["limites"]["clientes"])
        self.assertTrue(summary["limites"]["alertas"])
        self.assertEqual(summary["clientes"][0]["horarios_entrega"], ["09:30:00"])
        self.assertNotIn("rut_empresa", summary["clientes"][0])
        self.assertEqual(summary["totales"]["aceptadas"], 2)
        c.execute.assert_any_call(CLIENT_SQL, (3,))
        a.execute.assert_any_call(ALERT_SQL, (NOW - timedelta(days=30), 3))
        c.__exit__.assert_called_once()
        a.__exit__.assert_called_once()

    def test_identity_checks_precede_data_access(self):
        for field, value in (("session_role", "postgres"), ("current_role", "postgres"),
                             ("rls", False), ("read_only", "off")):
            c, cursor = self.connection(ROLE_CLIENTES, {CLIENT_SQL: []})
            cursor.fetchone.return_value[field] = value
            self.connector.return_value = c
            with self.subTest(field=field), self.assertRaises(SourceUnavailable):
                self.panel.summary(NOW)
            self.assertNotIn(CLIENT_SQL, [call.args[0] for call in c.execute.call_args_list])
            c.__exit__.assert_called_once()

    def test_snapshot_only_uses_private_function_on_one_connection(self):
        rows = [dict(demo_rows(NOW)[0], id=i, monto=Decimal("123456.78")) for i in range(1, 403)]
        def page(params):
            last, limit = params
            return [r for r in rows if r["id"] > last][:limit]
        conn, _ = self.connection(ROLE_RADAR, {CANDIDATE_SQL: page, TAIL_SQL: page})
        self.connector.return_value = conn
        out, limited, _, _ = self.panel.snapshot()
        self.assertEqual(len(out), 402)
        self.assertFalse(limited)
        self.assertEqual(out[0]["monto"], "123456.78")
        calls = [c.args[1] for c in conn.execute.call_args_list if c.args[0] == CANDIDATE_SQL]
        self.assertEqual(calls, [(0, 200), (200, 200), (400, 200)])
        self.connector.assert_called_once()
        conn.__exit__.assert_called_once()

    def test_snapshot_cap_tail_and_non_advancing_id(self):
        rows = [dict(demo_rows(NOW)[0], id=i) for i in range(1, 8)]
        page=lambda args: [r for r in rows if r["id"] > args[0]][:args[1]]
        conn, _ = self.connection(ROLE_RADAR, {CANDIDATE_SQL: page, TAIL_SQL: page})
        self.connector.return_value=conn
        # Conservar el paginador real, reducir su tope sólo en el ensayo.
        from laboratorio_faro import fetch_snapshot
        def cap_reader(*args):
            return fetch_snapshot(*args, cap=5)
        with patch("admin_postgres.fetch_snapshot", side_effect=cap_reader):
            selected, limited, _, _ = self.panel.snapshot()
        self.assertEqual(len(selected),5)
        self.assertTrue(limited)
        conn.execute.assert_any_call(TAIL_SQL,(5,1))
        conn, _ = self.connection(ROLE_RADAR, {CANDIDATE_SQL: [{"id":1},{"id":1}]})
        self.connector.return_value=conn
        with self.assertRaises(RuntimeError):
            self.panel.snapshot()

    def test_invalid_database_value_and_deadline(self):
        with self.assertRaises(SourceUnavailable):
            json_value(Decimal("NaN"))
        conn, _ = self.connection(ROLE_CLIENTES, {CLIENT_SQL: []})
        self.connector.return_value=conn
        with patch("admin_postgres.monotonic", side_effect=[0,0,100]), self.assertRaises(SourceUnavailable):
            self.panel.summary(NOW)
        self.assertNotIn(CLIENT_SQL,[c.args[0] for c in conn.execute.call_args_list])


    def test_summary_informe_rating_only_aggregate_restricted_connection(self):
        self.panel.valoraciones=True
        c, _=self.connection(ROLE_CLIENTES,{CLIENT_SQL:[]})
        a, _=self.connection(ROLE_RADAR,{ALERT_SQL:[]})
        v, _=self.connection(ROLE_CLIENTES,{RATINGS_SQL:[dict(valor=1,cantidad=2),dict(valor=3,cantidad=5)]})
        self.connector.side_effect=[c,a,v]
        summary=self.panel.summary(NOW)
        self.assertEqual(summary["valoraciones_informes"],dict(disponible=True,total=7,por_valor={"1":2,"2":0,"3":5}))
        self.assertFalse(summary["valoraciones"]["disponible"])
        v.execute.assert_any_call(RATINGS_SQL,(NOW-timedelta(days=30),NOW))
        self.assertNotIn("token",RATINGS_SQL)
        self.assertNotIn("mensaje_id",RATINGS_SQL)
        self.assertNotIn("comentario",RATINGS_SQL)

    def test_summary_ratings_disabled_by_default(self):
        c, _=self.connection(ROLE_CLIENTES,{CLIENT_SQL:[]})
        a, _=self.connection(ROLE_RADAR,{ALERT_SQL:[]})
        self.connector.side_effect=[c,a]
        self.assertEqual(self.panel.summary(NOW)["valoraciones_informes"],dict(disponible=False,total=None,por_valor={}))
        self.assertEqual(self.connector.call_count,2)

    def test_summary_ratings_bad_permission_does_not_break_main_summary(self):
        self.panel.valoraciones=True
        c, _=self.connection(ROLE_CLIENTES,{CLIENT_SQL:[]})
        a, _=self.connection(ROLE_RADAR,{ALERT_SQL:[]})
        v, cursor=self.connection(ROLE_CLIENTES,{RATINGS_SQL:[]})
        cursor.fetchone.return_value["rls"]=False
        self.connector.side_effect=[c,a,v]
        summary=self.panel.summary(NOW)
        self.assertFalse(summary["valoraciones_informes"]["disponible"])
        self.assertIsNone(summary["valoraciones_informes"]["total"])
        self.assertNotIn(RATINGS_SQL,[x.args[0] for x in v.execute.call_args_list])

    def test_summary_valid_empty_distinct_from_unavailable_and_bad_values(self):
        from admin_faro import resumen_valoraciones_informes
        self.assertEqual(resumen_valoraciones_informes([]),dict(disponible=True,total=0,por_valor={"1":0,"2":0,"3":0}))
        self.assertEqual(resumen_valoraciones_informes(None)["total"],None)
        for filas in ([{"valor":4,"cantidad":1}],[{"valor":1,"cantidad":-1}],[{"valor":1,"cantidad":1},{"valor":1,"cantidad":2}]):
            with self.assertRaises(ValueError):
                resumen_valoraciones_informes(filas)

    def test_rating_feature_opt_in(self):
        self.assertFalse(self.panel.valoraciones)
        enabled=RestrictedPanel.from_settings(dict(self.settings,FARO_PANEL_VALORACIONES_INFORMES="1"),connector=self.connector)
        self.assertTrue(enabled.valoraciones)

    def test_history_only_accessible_with_explicit_role_and_isolated_clients(self):
        self.panel.historial=True
        clients=[dict(rut_empresa=r, nombre_empresa=r, estado="activo", plan="pro")
                 for r in ("TEST-A","TEST-B","TEST-C")]
        c, _=self.connection(ROLE_CLIENTES,{CLIENT_SQL:clients})
        a, _=self.connection(ROLE_RADAR,{ALERT_SQL:[]})
        reports=[
            dict(rut_cliente="TEST-A",numero="1",cantidad=4,estado="aceptado",valor=3,
                 comentario="<script>alert(1)</script>",mensaje_id="hidden-1",token_hash="hidden"),
            dict(rut_cliente="TEST-B",numero="1",cantidad=1,estado="aceptado",valor=None)]
        counts=[dict(rut_cliente="TEST-A",total=25,aceptados=23,insatisfechos=1,medios=2,satisfechos=4),
                dict(rut_cliente="TEST-B",total=1,aceptados=1,insatisfechos=0,medios=0,satisfechos=0)]
        h, _=self.connection(ROLE_CLIENTES,{REPORT_COUNTS_SQL:counts,REPORT_HISTORY_SQL:reports})
        self.connector.side_effect=[c,a,h]
        summary=self.panel.summary(NOW)
        a,b,c=summary["clientes"]
        self.assertTrue(summary["historial_informes_disponible"])
        self.assertEqual(a["informes"]["aceptados"],23)
        self.assertTrue(a["informes"]["parcial"])
        self.assertEqual(a["informes"]["por_valor"],{"1":1,"2":2,"3":4})
        self.assertEqual(a["informes"]["recientes"][0]["valor"],3)
        self.assertEqual(b["informes"]["recientes"][0]["numero"],"1")
        self.assertIsNone(b["informes"]["recientes"][0]["comentario"])
        self.assertEqual(c["informes"]["total"],0)
        self.assertNotIn("mensaje_id",a["informes"]["recientes"][0])
        self.assertNotIn("token_hash",str(summary))
        self.assertNotIn("rut_cliente",str(summary))
        h.execute.assert_any_call(REPORT_HISTORY_SQL,(["TEST-A","TEST-B","TEST-C"],20,1000))
        h.__exit__.assert_called_once()

    def test_history_permission_failure_preserves_other_summary(self):
        self.panel.historial=True
        c, _=self.connection(ROLE_CLIENTES,{CLIENT_SQL:[]})
        a, _=self.connection(ROLE_RADAR,{ALERT_SQL:[]})
        def denied(_): raise PermissionError("secret")
        h, _=self.connection(ROLE_CLIENTES,{REPORT_COUNTS_SQL:denied})
        self.connector.side_effect=[c,a,h]
        summary=self.panel.summary(NOW)
        self.assertFalse(summary["historial_informes_disponible"])
        self.assertNotIn("secret",str(summary))
        self.assertEqual(summary["totales"]["total"],0)
        self.assertNotIn(REPORT_HISTORY_SQL,[x.args[0] for x in h.execute.call_args_list])

    def test_history_rls_failure_denies_queries(self):
        self.panel.historial=True
        c, _=self.connection(ROLE_CLIENTES,{CLIENT_SQL:[]})
        a, _=self.connection(ROLE_RADAR,{ALERT_SQL:[]})
        h, cur=self.connection(ROLE_CLIENTES,{REPORT_COUNTS_SQL:[]})
        cur.fetchone.side_effect=[
            dict(current_role=ROLE_CLIENTES,session_role=ROLE_CLIENTES,read_only="on",rls=True),
            dict(rls=False)]
        self.connector.side_effect=[c,a,h]
        self.assertFalse(self.panel.summary(NOW)["historial_informes_disponible"])
        self.assertNotIn(REPORT_COUNTS_SQL,[x.args[0] for x in h.execute.call_args_list])
