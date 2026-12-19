"""Integración voluntaria Linux: dos PostgreSQL temporales, TLS, SCRAM, ACL y WSGI.
Reutiliza el ZIP FARO_roles_restringidos_propuesta de la etapa anterior.
No conecta jamás a una base externa. Ejecutar desde la raíz del repositorio.
"""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import secrets
import select
import ssl
import socketserver
from threading import Thread
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from admin_postgres import (RestrictedPanel, ROLE_CLIENTES, ROLE_RADAR, PROJECT_RADAR,
                            PROJECT_CLIENTES, connect_postgres)
from admin_render import create_app
from test_admin_render import TestRender, SETTINGS, ORIGIN

FILES = {
    ROLE_CLIENTES: ("pruebas/00_fixture_comun.sql", "pruebas/01_fixture_clientes.sql",
                    "sql/01_faro_clientes_propuesto.sql"),
    ROLE_RADAR: ("pruebas/00_fixture_comun.sql", "pruebas/02_fixture_radar.sql",
                 "pruebas/03_vistas_existentes_fixture.sql", "sql/02_radar_faro_propuesto.sql")
}


def binary(name):
    path = str(Path(os.environ["PG_BINDIR"]) / name) if "PG_BINDIR" in os.environ else shutil.which(name)
    if not path:
        raise RuntimeError(f"No se encontró {name}: configure PG_BINDIR")
    return path


def run(args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=30, **kwargs)


@contextmanager
def cluster(root, fixture, role, password):
    root.mkdir()
    data = root / "data"
    admin_password = secrets.token_hex(32)
    pwfile = root / "pwfile"
    pwfile.write_text(admin_password + "\n")
    pwfile.chmod(0o600)
    run([binary("initdb"), "-D", str(data), "-U", "postgres", "--auth-host=scram-sha-256",
         "--auth-local=reject", "--no-locale", "--encoding=UTF8", "--pwfile=" + str(pwfile)])
    pwfile.unlink()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    try:
        run([binary("pg_ctl"), "-D", str(data), "-l", str(root/"server.log"),
             "-o", f"-k '' -h 127.0.0.1 -p {port} -c shared_memory_type=mmap "
             f"-c dynamic_shared_memory_type=mmap",
             "-w", "start"])
        sql = "\n".join((fixture/path).read_text(encoding="utf-8") for path in FILES[role])
        # LOGIN sólo para estas identidades ficticias, contraseña aleatoria no mostrada.
        sql += f"\nRESET ROLE; ALTER ROLE {role} LOGIN PASSWORD '{password}';\n"
        run([binary("psql"), "-X", "-h", "localhost", "-p", str(port),
             "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-q"],
             env={**os.environ, "PGHOSTADDR": "127.0.0.1", "PGPASSWORD": admin_password,
                  "PGSSLMODE": "disable", "PGGSSENCMODE": "disable"}, input=sql)
        yield port
    finally:
        subprocess.run([binary("pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "stop"],
                       capture_output=True, text=True, timeout=30)


@contextmanager
def tls_bridge(port, ca, key):
    """Terminador TLS ficticio, exclusivamente loopback, como el pooler externo.
    Permite ensayar verify-full aun con PostgreSQL local compilado sin SSL.
    El tramo puente -> clúster es local sin TLS; la conexión del cliente sí lo usa.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(ca, key)
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                self.request.settimeout(5)
                initial = b""
                while len(initial) < 8:
                    chunk = self.request.recv(8-len(initial))
                    if not chunk:
                        return
                    initial += chunk
                if initial != b"\x00\x00\x00\x08\x04\xd2\x16\x2f":
                    return  # Exigir la negociación SSL de PostgreSQL.
                self.request.sendall(b"S")
                with context.wrap_socket(self.request, server_side=True) as secured:
                    with socket.create_connection(("127.0.0.1", port), timeout=5) as database:
                        while True:
                            if secured.pending():
                                ready = [secured]
                            else:
                                ready, _, _ = select.select([secured, database], [], [], 30)
                            if not ready:
                                return
                            for source in ready:
                                chunk = source.recv(65536)
                                if not chunk:
                                    return
                                (database if source is secured else secured).sendall(chunk)
            except (OSError, ssl.SSLError):
                return  # Incluye el rechazo deliberado de un certificado en el test.
    class Server(socketserver.ThreadingTCPServer):
        daemon_threads=True
    with Server(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join(timeout=5)


def main(fixture):
    # La ruta únicamente contiene los SQL de ensayo ya validados, no credenciales.
    with TemporaryDirectory(prefix="faro_panel_pg_") as temp, ExitStack() as stack:
        root = Path(temp)
        ca, key = root/"server.crt", root/"server.key"
        run(["openssl", "req", "-new", "-x509", "-days", "1", "-nodes", "-newkey", "rsa:2048",
             "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
             "-keyout", str(key), "-out", str(ca)])
        key.chmod(0o600)
        passwords = {role: secrets.token_urlsafe(48) for role in FILES}
        backend_ports = {role: stack.enter_context(cluster(root/role, fixture, role, passwords[role]))
                         for role in FILES}
        ports = {role: stack.enter_context(tls_bridge(port, ca, key)) for role, port in backend_ports.items()}
        settings = dict(SETTINGS, FARO_PANEL_MODE="real",
                        FARO_CLIENTES_DB_HOST=f"db.{PROJECT_CLIENTES}.supabase.co",
                        FARO_RADAR_DB_HOST=f"db.{PROJECT_RADAR}.supabase.co",
                        FARO_CLIENTES_DB_PASSWORD=passwords[ROLE_CLIENTES],
                        FARO_RADAR_DB_PASSWORD=passwords[ROLE_RADAR],
                        FARO_CLIENTES_DB_CA=str(ca), FARO_RADAR_DB_CA=str(ca))
        calls = []
        def connector(**kwargs):
            role = kwargs["user"]
            assert role in ports and kwargs["sslmode"] == "verify-full" and kwargs["port"] == 5432
            # El test redirige explícitamente al clúster local, antes de cualquier DNS.
            conn = connect_postgres(**dict(kwargs, host="localhost", hostaddr="127.0.0.1", port=ports[role]))
            assert conn.pgconn.ssl_in_use
            calls.append(role)
            return conn
        source = RestrictedPanel.from_settings(settings, connector=connector)
        TestRender.setUpClass()
        test = TestRender()
        test.setUp()
        app = create_app(settings, jwks_factory=test.factory, source_factory=Mock(return_value=source))
        assert test.call("/api/resumen", app=app)[0] == 403 and not calls
        assert test.call("/healthz", app=app)[0] == 200 and not calls
        code, _, raw = test.valid("/api/resumen", app=app)
        assert code == 200, "Resumen real de ensayo falló"
        summary = json.loads(raw)
        assert not summary["demo"] and summary["totales"]["total"] == 2
        assert summary["totales"]["aceptadas"] == 1 and not summary["valoraciones"]["disponible"]
        assert calls == [ROLE_CLIENTES, ROLE_RADAR]
        assert b"NO_EXPONER" not in raw and b"rut_empresa" not in raw
        print("OK resumen WSGI/TLS: 2 clientes y 1 alerta reciente, sin columnas privadas")
        assert json.loads(test.valid("/api/laboratorio/catalogo", app=app)[2])["real"]
        config = dict(rubros=["ferreteria"], productos=["pernos"], regiones=[14])
        for _ in range(2):
            code, _, raw = test.valid("/api/laboratorio/simular", method="POST", app=app,
                                      origin=ORIGIN, body=json.dumps(config).encode())
            assert code == 200, "Laboratorio real de ensayo falló"
            result = json.loads(raw)
            assert not result["demo"] and not result["parcial"] and result["total"] == 3
            assert {r["id"] for r in result["resultados"]} == {"1","2","6"}
            assert b"NO_EXPONER" not in raw
        assert calls == [ROLE_CLIENTES, ROLE_RADAR, ROLE_RADAR]
        print("OK laboratorio WSGI/TLS: 3 candidatas, función privada y caché sin nueva conexión")
        code, _, raw = test.valid("/api/laboratorio/simular", method="POST", app=app,
                                  origin=ORIGIN, body=json.dumps(dict(config, refresh=True)).encode())
        assert code == 200 and calls[-2:] == [ROLE_RADAR, ROLE_RADAR] and len(calls)==4
        # Verificar que un certificado con hostname incorrecto no es aceptado.
        import psycopg
        args = source.radar.connection_args()
        try:
            conn = connect_postgres(**dict(args, host="incorrecto.invalid", hostaddr="127.0.0.1",
                                           port=ports[ROLE_RADAR]))
        except psycopg.OperationalError:
            pass
        else:
            conn.close()
            raise AssertionError("TLS aceptó hostname incorrecto")
        print("OK TLS verify-full: identidad de servidor incorrecta rechazada")
        print("OK integración local completa; ninguna conexión a producción")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python tests_render/probar_postgres_local.py /ruta/roles_faro")
    main(Path(sys.argv[1]).resolve())
