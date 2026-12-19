"""Centro de control FARO en Render: WSGI aislado, sólo demostración.
La protección es doble: secreto del proxy y JWT de Cloudflare Access.
No utiliza credenciales de Supabase ni ejecuta entregas.
"""
from hmac import compare_digest
import json
import os
from pathlib import Path
import re

import jwt
from admin_faro import ASSETS, RADAR, demo_data
from laboratorio_faro import Laboratory, LabInputError

CATALOG = Path(__file__).resolve().with_name("rubros_faro_v4.json")
MAX_BODY = 16384
ASSET_TYPES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/admin.css": ("admin.css", "text/css; charset=utf-8"),
    "/admin.js": ("admin.js", "text/javascript; charset=utf-8"),
    "/laboratorio.js": ("laboratorio.js", "text/javascript; charset=utf-8"),
}
SECURITY_HEADERS = (
    ("Cache-Control", "no-store"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
)


def _never(*args, **kwargs):
    raise RuntimeError("El despliegue demo no consulta fuentes externas")


class Access:
    def __init__(self, settings, jwks_factory=jwt.PyJWKClient):
        team = settings.get("FARO_ACCESS_TEAM", "")
        self.audience = settings.get("FARO_ACCESS_AUD", "")
        self.email = settings.get("FARO_ACCESS_EMAIL", "").strip().lower()
        self.secret = settings.get("FARO_PROXY_SECRET", "")
        self.origin = settings.get("FARO_PUBLIC_ORIGIN", "")
        # Sólo el dominio exacto del Worker: no comodines ni URL elegida por el cliente.
        valid_origin = re.fullmatch(r"https://[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev", self.origin)
        if not (re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", team)
                and re.fullmatch(r"[a-f0-9]{64}", self.audience)
                and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", self.email)
                and re.fullmatch(r"[A-Za-z0-9_-]{43,128}", self.secret)
                and valid_origin):
            raise ValueError("Configuración de acceso incompleta o inválida")
        self.issuer = f"https://{team}.cloudflareaccess.com"
        self.jwks = jwks_factory(self.issuer + "/cdn-cgi/access/certs", timeout=5, lifespan=300)

    def authorized(self, environ):
        secret = environ.get("HTTP_X_FARO_PROXY_SECRET", "")
        token = environ.get("HTTP_CF_ACCESS_JWT_ASSERTION", "")
        if not isinstance(secret, str) or not compare_digest(secret.encode(), self.secret.encode()):
            return False
        if not isinstance(token, str) or not 1 <= len(token) <= 8192:
            return False
        try:
            # No usar 'alg' del JWT como lista de algoritmos admitidos.
            if jwt.get_unverified_header(token).get("alg") != "RS256":
                return False
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer,
                                audience=self.audience, options={"require": ["exp", "iat", "iss", "aud", "sub", "email"]})
            email = claims["email"]
            return isinstance(email, str) and compare_digest(email.lower().encode(), self.email.encode())
        except Exception:
            # Incluye ausencia de clave, rotación inaccesible, firma y claims inválidos.
            # No registrar token, cabeceras, secretos ni contenido de la petición.
            return False


def _reply(start_response, status, body, content_type="application/json; charset=utf-8"):
    if not isinstance(body, bytes):
        body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
    start_response(status, [("Content-Type", content_type), ("Content-Length", str(len(body))), *SECURITY_HEADERS])
    return [body]


def create_app(settings=None, *, jwks_factory=jwt.PyJWKClient, catalog_path=CATALOG):
    """Sin configuración válida, el servicio arranca cerrado (salvo healthz)."""
    try:
        access = Access(os.environ if settings is None else settings, jwks_factory)
    except ValueError:
        access = None
    lab = Laboratory(real=False, reader=_never, url=RADAR, key_provider=_never, catalog_path=catalog_path)

    def app(environ, start_response):
        method = environ.get("REQUEST_METHOD", "")
        path = environ.get("PATH_INFO", "")
        if path == "/healthz" and method == "GET":
            # No revelar configuración, estado de autenticación, clientes ni firmas.
            return _reply(start_response, "200 OK", {"status": "ok"})
        if access is None or not access.authorized(environ):
            return _reply(start_response, "403 Forbidden", {"error": "Acceso no autorizado"})
        if method == "GET" and path in ASSET_TYPES:
            filename, mime = ASSET_TYPES[path]
            return _reply(start_response, "200 OK", (ASSETS / filename).read_bytes(), mime)
        if method == "GET" and path == "/api/resumen":
            return _reply(start_response, "200 OK", demo_data())
        if method == "GET" and path == "/api/laboratorio/catalogo":
            try:
                return _reply(start_response, "200 OK", lab.options())
            except Exception:
                return _reply(start_response, "503 Service Unavailable", {"error": "No se pudo cargar el catálogo fijado"})
        if method == "POST" and path == "/api/laboratorio/simular":
            if environ.get("HTTP_ORIGIN") != access.origin:
                return _reply(start_response, "403 Forbidden", {"error": "Origen no autorizado"})
            try:
                size = int(environ.get("CONTENT_LENGTH") or "0")
                content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
                if not 1 <= size <= MAX_BODY or content_type != "application/json":
                    raise ValueError()
                raw = environ["wsgi.input"].read(size)
                if len(raw) != size:
                    raise ValueError()
                return _reply(start_response, "200 OK", lab.run(json.loads(raw)))
            except LabInputError as exc:
                return _reply(start_response, "400 Bad Request", {"error": str(exc)})
            except (ValueError, UnicodeError):
                return _reply(start_response, "400 Bad Request", {"error": "Solicitud inválida"})
            except Exception:
                return _reply(start_response, "503 Service Unavailable", {"error": "No fue posible simular la muestra"})
        return _reply(start_response, "404 Not Found", {"error": "No disponible"})

    return app


application = create_app()
