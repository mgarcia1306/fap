import io
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from admin_render import create_app, CATALOG
from perfiles_alertas import CATALOGO_SHA256
from hashlib import sha256

TEAM = "faro-ficticio"
ISSUER = f"https://{TEAM}.cloudflareaccess.com"
EMAIL = "prueba@example.invalid"
AUD = "a" * 64
SECRET = "X" * 43
ORIGIN = "https://faro-admin.faro-radar.workers.dev"
SETTINGS = dict(FARO_ACCESS_TEAM=TEAM, FARO_ACCESS_AUD=AUD, FARO_ACCESS_EMAIL=EMAIL,
                FARO_PROXY_SECRET=SECRET, FARO_PUBLIC_ORIGIN=ORIGIN)

class TestRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        cls.other = rsa.generate_private_key(public_exponent=65537,key_size=2048)

    def setUp(self):
        self.keys = Mock()
        self.keys.get_signing_key_from_jwt.return_value = SimpleNamespace(key=self.private.public_key())
        self.factory = Mock(return_value=self.keys)
        self.app = create_app(SETTINGS,jwks_factory=self.factory)

    def token(self, *, signing_key=None, **claims):
        now = int(time.time())
        values = dict(iss=ISSUER,aud=[AUD],sub="usuario-ficticio",email=EMAIL,iat=now-1,exp=now+60)
        values.update(claims)
        return jwt.encode(values,signing_key or self.private,algorithm="RS256",headers={"kid":"test"})

    def call(self,path="/",method="GET",body=b"",token=None,secret=None,origin=None,app=None,**env):
        environ = dict(REQUEST_METHOD=method,PATH_INFO=path,CONTENT_LENGTH=str(len(body)),CONTENT_TYPE="application/json", **{"wsgi.input":io.BytesIO(body)})
        if token is not None:environ["HTTP_CF_ACCESS_JWT_ASSERTION"]=token
        if secret is not None:environ["HTTP_X_FARO_PROXY_SECRET"]=secret
        if origin is not None:environ["HTTP_ORIGIN"]=origin
        environ.update(env)
        result=[]
        raw=b"".join((app or self.app)(environ,lambda status,headers:result.extend((int(status.split()[0]),dict(headers)))))
        return (*result,raw)

    def valid(self,*args,**kwargs):
        return self.call(*args,token=self.token(),secret=SECRET,**kwargs)

    def test_health_only_public_and_fail_closed_if_unconfigured(self):
        app=create_app({},jwks_factory=self.factory)
        self.assertEqual(self.call("/healthz",app=app)[0],200)
        for path in ("/","/admin.js","/admin.css","/laboratorio.js","/api/resumen","/api/laboratorio/catalogo","/api/laboratorio/simular"):
            self.assertEqual(self.call(path,app=app,token=self.token(),secret=SECRET)[0],403)
            self.assertEqual(self.call(path)[0],403)
        self.keys.get_signing_key_from_jwt.assert_not_called()

    def test_proxy_secret_required_even_with_token(self):
        for secret in (None,"incorrecto"):
            self.assertEqual(self.call("/api/resumen",token=self.token(),secret=secret)[0],403)
        self.assertEqual(self.call("/api/resumen",secret=SECRET)[0],403)
        self.keys.get_signing_key_from_jwt.assert_not_called()

    def test_reject_bad_claims_signature_and_alg(self):
        invalid=[self.token(aud=["otro"]), self.token(iss="https://otro.cloudflareaccess.com"),
                 self.token(email="otro@example.invalid"), self.token(exp=int(time.time())-10),
                 self.token(iat=int(time.time())+300), self.token(signing_key=self.other),
                 jwt.encode({"aud":AUD},"a"*43,algorithm="HS256"), "cabecera.jwt.invalida"]
        for token in invalid:
            self.assertEqual(self.call("/api/resumen",token=token,secret=SECRET)[0],403)

    def test_jwks_failure_denies(self):
        self.keys.get_signing_key_from_jwt.side_effect=RuntimeError("No disponible")
        self.assertEqual(self.valid("/api/resumen")[0],403)

    def test_assets_and_demo_summary_with_verified_jwt(self):
        self.factory.assert_called_once_with(ISSUER+"/cdn-cgi/access/certs",timeout=5,lifespan=300)
        for path in ("/","/admin.js","/admin.css","/laboratorio.js"):
            status,headers,body=self.valid(path)
            self.assertEqual(status,200);self.assertTrue(body);self.assertEqual(headers["Cache-Control"],"no-store")
            self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
        status,headers,body=self.valid("/api/resumen")
        data=json.loads(body)
        self.assertEqual(status,200);self.assertTrue(data["demo"]);self.assertEqual(data["totales"]["total"],5)
        self.assertEqual(data["valoraciones_informes"], {"disponible":True,"total":8,"por_valor":{"1":1,"2":2,"3":5}})
        self.assertIn(b"Satisfacci",self.valid("/")[2])
        self.assertNotIn(SECRET.encode(),body)
        self.assertNotIn("Access-Control-Allow-Origin",headers)

    def test_pinned_catalog_and_simulation(self):
        self.assertEqual(sha256(CATALOG.read_bytes()).hexdigest(),CATALOGO_SHA256)
        status,_,body=self.valid("/api/laboratorio/catalogo")
        self.assertEqual(status,200);data=json.loads(body);self.assertFalse(data["real"]);self.assertTrue(data["grupos"])
        config=dict(rubros=[],productos=["pernos"],regiones=[14],alternativas=["material de fijación"])
        status,_,body=self.valid("/api/laboratorio/simular",method="POST",body=json.dumps(config).encode(),origin=ORIGIN)
        self.assertEqual(status,200,body);self.assertTrue(json.loads(body)["demo"])

    def test_no_mutation_or_cross_origin(self):
        for path in ("/login","/logout","/api/resumen","/api/clientes","/../.env"):
            self.assertEqual(self.valid(path,method="POST",body=b"{}",origin=ORIGIN)[0],404)
        path="/api/laboratorio/simular"
        self.assertEqual(self.valid(path,method="POST",body=b"{}",origin="https://otro.example")[0],403)
        self.assertEqual(self.valid(path,method="POST",body=b"{}",origin=None)[0],403)
        self.assertEqual(self.valid(path,method="POST",body=b"x"*16385,origin=ORIGIN)[0],400)
        self.assertEqual(self.valid(path,method="POST",body=b"{}",origin=ORIGIN,CONTENT_TYPE="text/plain")[0],400)
        self.assertEqual(self.valid(path,method="POST",body=b"no json",origin=ORIGIN)[0],400)

    def test_demo_does_not_build_real_source_even_with_credentials(self):
        factory=Mock(side_effect=AssertionError("No conexión"))
        app=create_app(dict(SETTINGS,FARO_CLIENTES_DB_PASSWORD="no-usar"),
                       jwks_factory=self.factory,source_factory=factory)
        self.assertTrue(json.loads(self.valid("/api/resumen",app=app)[2])["demo"])
        factory.assert_not_called()

    def test_real_misconfigured_never_falls_back_to_demo(self):
        config=dict(rubros=[],productos=["pernos"],regiones=[14])
        for mode in ("real","typo",""):
            app=create_app(dict(SETTINGS,FARO_PANEL_MODE=mode),
                           jwks_factory=self.factory,source_factory=Mock(side_effect=RuntimeError("SECRET FICTICIO")))
            self.assertEqual(self.call("/healthz",app=app)[0],200)
            self.assertEqual(self.call("/api/resumen",app=app)[0],403)
            for path in ("/api/resumen","/api/laboratorio/catalogo"):
                code,_,body=self.valid(path,app=app)
                self.assertEqual(code,503)
                self.assertNotIn(b"SECRET",body)
            self.assertEqual(self.valid("/api/laboratorio/simular",method="POST",
                                        body=json.dumps(config).encode(),origin=ORIGIN,app=app)[0],503)

    def test_real_mode_authenticated_reads_cache_and_validation(self):
        from admin_faro import summarize
        from laboratorio_faro import demo_rows
        from datetime import datetime,timezone
        now=datetime.now(timezone.utc)
        source=Mock()
        source.summary.return_value=summarize([],[],[],now,feedback_available=False)
        source.snapshot.return_value=(demo_rows(now),False,now,now)
        app=create_app(dict(SETTINGS,FARO_PANEL_MODE="real"),jwks_factory=self.factory,
                       source_factory=Mock(return_value=source))
        self.assertEqual(self.call("/healthz",app=app)[0],200)
        self.assertEqual(self.call("/api/resumen",app=app)[0],403)
        source.summary.assert_not_called()
        result=json.loads(self.valid("/api/resumen",app=app)[2])
        self.assertFalse(result["demo"]);self.assertFalse(result["logout_local"])
        self.assertFalse(result["valoraciones"]["disponible"])
        self.assertTrue(json.loads(self.valid("/api/laboratorio/catalogo",app=app)[2])["real"])
        config=dict(rubros=[],productos=["pernos"],regiones=[14])
        path="/api/laboratorio/simular"
        def sim(conf,origin=ORIGIN):
            return self.valid(path,method="POST",body=json.dumps(conf).encode(),origin=origin,app=app)
        self.assertEqual(sim(config,"https://otro.invalid")[0],403)
        self.assertEqual(sim(dict(config,regiones=[100]))[0],400)
        source.snapshot.assert_not_called()
        for _ in range(2):
            code,_,body=sim(config)
            self.assertEqual(code,200,body);self.assertFalse(json.loads(body)["demo"])
        source.snapshot.assert_called_once()
        self.assertEqual(sim(dict(config,refresh=True))[0],200)
        self.assertEqual(source.snapshot.call_count,2)
        # La caída de una fuente no expone su diagnóstico ni un demo accidental.
        source.summary.side_effect=ValueError("SECRET DB")
        self.assertEqual(self.valid("/api/resumen",app=app)[0],503)
        source.snapshot.side_effect=ValueError("SECRET DB")
        code,_,body=sim(dict(config,refresh=True));self.assertEqual(code,503)
        self.assertNotIn(b"SECRET",body)

    def test_simulation_concurrency_is_bounded(self):
        from threading import Thread, Event
        from datetime import datetime, timezone
        from laboratorio_faro import demo_rows
        entered, release = Event(), Event()
        now=datetime.now(timezone.utc)
        source=Mock()
        def snapshot():
            entered.set()
            if not release.wait(3):
                raise RuntimeError("Timeout fixture")
            return demo_rows(now),False,now,now
        source.snapshot.side_effect=snapshot
        app=create_app(dict(SETTINGS,FARO_PANEL_MODE="real"),jwks_factory=self.factory,
                       source_factory=Mock(return_value=source))
        body=json.dumps(dict(rubros=[],productos=["pernos"],regiones=[14])).encode()
        def sim():
            return self.valid("/api/laboratorio/simular",method="POST",body=body,origin=ORIGIN,app=app)
        first=[]
        thread=Thread(target=lambda:first.append(sim()[0]))
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(sim()[0],429)
        finally:
            release.set();thread.join(5)
        self.assertEqual(first,[200])
        self.assertEqual(sim()[0],200)

if __name__ == "__main__":unittest.main()
