from unittest.mock import Mock,patch
import unittest
from datetime import datetime,timezone,time,timedelta
from perfiles_alertas import perfil_comercial, pagina_clientes, HOST_CLIENTES
from io import BytesIO
from openpyxl import load_workbook
from motor_alertas import run,candidatos
from perfiles_alertas import cargar_perfiles,proxima_entrega,cargar_planes,CHILE
from reporte_alertas import preparar_correo
from test_motor_alertas import FakeDB,response

AHORA=datetime(2026,11,30,14,tzinfo=timezone.utc)

PLANES = {"prueba":(time(9),), "pro":(time(9),time(17)), "premium":None}
PILOTO = (time(1),time(9),time(17))


def ficha(**cambios):
    base=dict(rut_empresa="FICTICIA",horarios_entrega=None,plan="premium",estado="activo",acepta_terminos=True,
              acepta_alertas=True,fecha_inicio="2026-11-27T10:00:00Z",fecha_fin=None,
              cobertura_tipo="REGIONAL",cobertura=[14],productos_estrella=["cemento"],
              rubros_macro=[],exclusiones=["usado"])
    return dict(base,**cambios)

class Piloto(unittest.TestCase):
    def test_materiales_los_rios(self):
        db=FakeDB()
        db.ids=[1]
        def detalle(ticket,codigo):
            r=response(ticket,codigo)
            r["payload"].update(estado={"codigo":"publicada"},convocatoria={"estado_convocatoria":db.llamado},
                fechas={"fecha_cierre":"2030-12-01T12:00:00Z","fecha_ultimo_cambio":"2026-11-29T12:00:00Z"})
            r["payload"]["productos_solicitados"]=[{"codigo_producto":"30111601","nombre":"Cemento"}]
            return r
        perfiles=[perfil_comercial(ficha(rubros_macro=["3011"]),AHORA,PLANES)]
        args=dict(perfiles=perfiles,persistir=True,ejecutar=True,ticket="simulado",fetch=detalle,
                  ahora=datetime(2026,11,30,14,tzinfo=timezone.utc))
        self.assertEqual(run(db,**args)["encoladas"],1)
        repetida=run(db,**args)
        self.assertEqual((repetida["consultas"],repetida["encoladas"]),(0,0))
        db.llamado="2"
        db.saved.clear()  # la vista oculta la caché de la versión anterior
        self.assertEqual(run(db,**args)["encoladas"],1)
        correo=preparar_correo("Materiales Los Ríos",candidatos(db,14))
        adjunto=next(correo.iter_attachments())
        libro=load_workbook(BytesIO(adjunto.get_payload(decode=True)))
        self.assertEqual(libro.active["E2"].value,2)
        self.assertIsNone(correo["To"])
    def test_planes(self):
        ahora=datetime(2026,11,30,15,tzinfo=timezone.utc)
        self.assertEqual(proxima_entrega(dict(horarios=PLANES["pro"]),ahora).hour,17)
        self.assertEqual(proxima_entrega(dict(horarios=PLANES["prueba"]),ahora).day,1)
        self.assertEqual(proxima_entrega(dict(horarios=PLANES["premium"]),ahora),ahora)

class PerfilesFormulario(unittest.TestCase):
    def test_formulario_actual(self):
        from matching_alertas import evaluar
        p=perfil_comercial(ficha(monto_max=300000),AHORA,PLANES)
        self.assertEqual((p["id"],p["plan"],p["regiones"]),("FICTICIA","premium",[14]))
        o=dict(region_codigo=14,elegible_alerta=True,monto=240000,moneda="CLP")
        d=dict(productos_solicitados=[dict(nombre="Cemento Portland")])
        self.assertTrue(evaluar(p,o,d))
        self.assertFalse(evaluar(p,dict(o,monto=300001),d))
        self.assertFalse(evaluar(p,dict(o,moneda="USD"),d))
        self.assertFalse(evaluar(p,o,dict(d,descripcion="Usado")))
    def test_plantilla_y_adjunto(self):
        f=dict(codigo="FICTICIA",titulo="Cemento",region_codigo=14,fecha_cierre="2030-12-01",convocatoria=1)
        m=preparar_correo("<Prueba>",[f])
        html=m.get_body(preferencelist=("html",)).get_content()
        self.assertIn("&lt;Prueba&gt;",html)
        self.assertNotIn("{{",html)
        self.assertEqual({p["Content-ID"] for p in m.walk() if p["Content-ID"]},
                         {"<logo_header>"})

    def test_impresion_correo_dimensiones_intrinsecas_y_atributos(self):
        from html.parser import HTMLParser
        import struct
        import re
        class Imagenes(HTMLParser):
            def __init__(self):
                super().__init__()
                self.img=[]
            def handle_starttag(self,tag,attrs):
                if tag=="img":
                    self.img.append(dict(attrs))
        f=dict(codigo="FICTICIA",titulo="Cemento",region_codigo=14,fecha_cierre="2030-12-01",convocatoria=1)
        correo=preparar_correo("Prueba",[f])
        html=correo.get_body(preferencelist=("html",)).get_content()
        # Simula la pérdida de la hoja de estilos en la impresión de correo.
        sin_css=re.sub(r"<style\b[^>]*>.*?</style>","",html,flags=re.S|re.I)
        parser=Imagenes()
        parser.feed(sin_css)
        self.assertEqual([(im["src"],im["width"],im["height"]) for im in parser.img],
            [("cid:logo_header","150","86")])
        for im in parser.img:
            self.assertIn("width:"+im["width"]+"px",im["style"])
        partes={p["Content-ID"]:p for p in correo.walk() if p["Content-ID"]}
        for cid,maximo in (("<logo_header>",(165,95)),):
            png=partes[cid].get_payload(decode=True)
            self.assertEqual(png[:8],b"\x89PNG\r\n\x1a\n")
            ancho,alto=struct.unpack(">II",png[16:24])
            self.assertLessEqual(ancho,maximo[0])
            self.assertLessEqual(alto,maximo[1])
        self.assertIn('class="faro-opportunity" style=',sin_css)
        self.assertIn("Cemento",sin_css)
        self.assertIn("Ver en Mercado Público",sin_css)
        self.assertIn("oportunidades.xlsx",[p.get_filename() for p in correo.iter_attachments()])

    def test_estetica_correo_datos_y_advertencias(self):
        f=dict(codigo="FICTICIA",titulo="Cemento <especial>",region_codigo=14,
               fecha_cierre="2030-12-01T13:15:00Z",convocatoria=1,
               monto=1500000,moneda="CLP",organismo="Comprador",
               fecha_publicacion="2030-11-30T09:30:00Z",descripcion="Solicitud <especial>",proveedores_participantes=0,
               direccion_entrega="Avenida Uno 52, Región de Valparaíso",
               productos_solicitados=[dict(nombre="Cemento")],coincidentes=[dict(nombre="Cemento")])
        correo=preparar_correo("Prueba",[f])
        html=correo.get_body(preferencelist=("html",)).get_content()
        for texto in ("Los Ríos · 1 oportunidad", "$1.500.000 CLP", "01-12-2030 · 13:15",
                      "Cemento &lt;especial&gt;", "Avenida Uno", "región de entrega distinta",
                      "no confirma el lugar de entrega", "antes de cotizar", "oportunidad encontrada",
                      "30-11-2030 · 09:30", "Solicitud &lt;especial&gt;", "Primer llamado", "0 proveedor(es) participantes"):
            self.assertIn(texto,html)
        adjunto=next(correo.iter_attachments())
        hoja=load_workbook(BytesIO(adjunto.get_payload(decode=True))).active
        self.assertEqual(hoja["H2"].value,1500000)
        self.assertEqual(hoja["C2"].value,14)
        self.assertIn("Región del organismo comprador: Los Ríos",hoja["M2"].value)

    def test_requisitos_confirmados_y_competencia(self):
        f=dict(codigo="FICTICIA",titulo="Cemento",region_codigo=14,fecha_cierre="2030-12-01",
               convocatoria=1,total_ofertas_recibidas=11,proveedores_participantes=0,
               flags=dict(considera_requisitos_impacto_social_economico=True,
                          considera_requisitos_medioambientales=False))
        def html(fila):
            return preparar_correo("Prueba",[fila]).get_body(preferencelist=("html",)).get_content()
        cuerpo=html(f)
        self.assertIn("11 ofertas recibidas",cuerpo)
        self.assertNotIn("0 proveedor(es) participantes",cuerpo)
        self.assertIn("Considera requisitos de impacto social y económico",cuerpo)
        self.assertNotIn("Considera requisitos medioambientales",cuerpo)
        cuerpo=html(dict(f,total_ofertas_recibidas=0,
                         flags=dict(considera_requisitos_medioambientales=True,
                                    considera_requisitos_impacto_social_economico="false")))
        self.assertIn("0 ofertas recibidas",cuerpo)
        self.assertIn("Considera requisitos medioambientales",cuerpo)
        self.assertNotIn("Considera requisitos de impacto social y económico",cuerpo)
        cuerpo=html(dict(f,total_ofertas_recibidas=None,proveedores_participantes=None,flags=None))
        self.assertIn("<strong>Competencia:</strong> No disponible",cuerpo)
        self.assertNotIn("Considera requisitos",cuerpo)
        self.assertNotIn("¿Qué tan útil",cuerpo)

    def test_correo_agrupa_sin_region_sin_fallar(self):
        f=dict(codigo="FICTICIA",titulo="Cemento",region_codigo=14,fecha_cierre="2030-12-01",convocatoria=1)
        g=dict(f,codigo="SINREGION",region_codigo=None)
        correo=preparar_correo("Prueba",[f,g])
        html=correo.get_body(preferencelist=("html",)).get_content()
        self.assertIn("Los Ríos · 1 oportunidad",html)
        self.assertIn("Sin región informada · 1 oportunidad",html)
        self.assertIn("oportunidades encontradas",html)

    def test_valoracion_solo_visual_en_ensayo(self):
        f=dict(codigo="FICTICIA",titulo="Cemento",region_codigo=14,fecha_cierre="2030-12-01",convocatoria=2)
        normal=preparar_correo("Prueba",[f]).get_body(preferencelist=("html",)).get_content()
        demo=preparar_correo("Prueba",[f],valoracion_demo=True).get_body(preferencelist=("html",)).get_content()
        self.assertNotIn("¿Qué tan útil",normal)
        self.assertIn("Vista de ejemplo; no registra valoraciones.",demo)
        self.assertIn("★ 5",demo)
        self.assertIn("Segundo llamado",demo)
        self.assertNotIn("<script",demo.lower())

    def test_consentimiento_activacion_y_vigencia(self):
        for valores in (dict(acepta_alertas=None),dict(acepta_terminos=False),
                        dict(estado="pendiente"),dict(estado="inactivo"),dict(cobertura_tipo=None),
                        dict(cobertura=[]),dict(fecha_inicio="2026-12-01T00:00:00Z"),
                        dict(fecha_fin=AHORA.isoformat()),dict(plan="gratuito")):
            with self.subTest(valores=valores):
                self.assertIsNone(perfil_comercial(ficha(**valores),AHORA,PLANES))
        self.assertEqual(perfil_comercial(ficha(cobertura_tipo="NACIONAL",cobertura=[]),AHORA,PLANES)["regiones"],[])
    def test_paginacion_y_campos(self):
        leer=Mock(side_effect=[[ficha()],[ficha(rut_empresa="OTRA")],[]])
        self.assertEqual([p["id"] for p in cargar_perfiles(leer,AHORA,PLANES)],["FICTICIA","OTRA"])
        self.assertEqual(leer.call_args_list[1].args[0]["rut_empresa"],"gt.FICTICIA")
        self.assertNotIn("correo",leer.call_args.args[0]["select"])
    def test_origen_y_claves_separadas(self):
        with patch.dict("os.environ",{"FARO_CLIENTES_SECRET_KEY":"sb_secret_ficticia",
                                      "SUPABASE_SECRET_KEY":"otra"}),patch("perfiles_alertas.HTTPSConnection") as http:
            respuesta=http.return_value.getresponse.return_value
            respuesta.status=200
            respuesta.read.return_value=b"[]"
            self.assertEqual(pagina_clientes({}),[])
            http.assert_called_once_with(HOST_CLIENTES,timeout=30)
            metodo,ruta=http.return_value.request.call_args.args
            self.assertEqual((metodo,ruta),("GET","/rest/v1/clientes?"))
        with patch.dict("os.environ",{"FARO_CLIENTES_SECRET_KEY":"igual","SUPABASE_SECRET_KEY":"igual"}):
            with self.assertRaises(RuntimeError):
                pagina_clientes({})
    def test_sin_perfiles_no_lee_radar(self):
        db=Mock()
        self.assertEqual(run(db,perfiles=[])["consultas"],0)
        db.request.assert_not_called()

class EntregaPiloto(unittest.TestCase):
    def simular(self, error=None, cambio=False):
        from entrega_piloto import entregar
        perfil = dict(id="test",activo=True,plan="prueba",regiones=[5,13],terminos=["aseo"])
        f = dict(id=1,version="abc",codigo="FICTICIA",titulo="=aseo",region_codigo=5,
                 fecha_cierre="2099-01-01T15:00:00Z",convocatoria="1",elegible_alerta=True,
                 productos_solicitados=[dict(nombre="servicios de aseo")])
        estado = ["pendiente"]
        def request(tabla, metodo="GET", params=None, data=None, prefer=None):
            if tabla=="faro_candidatos":
                return [f]
            if tabla.startswith("rpc/"):
                return True
            if params["estado_entrega"] != "eq."+estado[-1]:
                return []
            estado.append(data["estado_entrega"])
            return [f]
        db, smtp = Mock(), Mock()
        db.request.side_effect = request
        smtp.send_message.side_effect = error
        with patch("entrega_piloto.destinatario",return_value="piloto@example.test"), patch("entrega_piloto.candidatos",return_value=[f]), patch("entrega_piloto.perfil_piloto",return_value=None if cambio else (perfil,"Mónica")) as releer:
            if cambio:
                with self.assertRaises(RuntimeError):
                    entregar(db,perfil,"Mónica",smtp)
                releer.assert_called_once_with("test","piloto@example.test")
                smtp.send_message.assert_not_called()
                return estado[-1]
            if error:
                with self.assertRaises(type(error)):
                    entregar(db,perfil,"Mónica",smtp)
            else:
                entregar(db,perfil,"Mónica",smtp)
            self.assertEqual(entregar(db,perfil,"Mónica",smtp),"sin oportunidades nuevas")
        smtp.send_message.assert_called_once()
        llamada = smtp.send_message.call_args
        self.assertEqual(llamada.kwargs,dict(from_addr="faro.radar@gmail.com",to_addrs=["piloto@example.test"]))
        mensaje = llamada.args[0]
        self.assertIn("FICTICIA", mensaje.get_body(preferencelist=("html",)).get_content())
        adjunto = next(mensaje.iter_attachments())
        hoja = load_workbook(BytesIO(adjunto.get_payload(decode=True))).active
        self.assertEqual((hoja["A2"].value,hoja["B2"].data_type),("FICTICIA","s"))
        return estado[-1]

    def test_aceptacion_y_deduplicacion(self):
        self.assertEqual(self.simular(),"aceptada")

    def test_perfil_cambiado_antes_de_smtp_devuelve_reserva(self):
        self.assertEqual(self.simular(cambio=True),"pendiente")

    def test_incierto_y_rechazado(self):
        import smtplib
        self.assertEqual(self.simular(smtplib.SMTPServerDisconnected()),"incierta")
        self.assertEqual(self.simular(smtplib.SMTPDataError(550,b"rejected")),"fallida")

class DestinatarioExclusivo(unittest.TestCase):
    def test_buzon_exacto(self):
        from entrega_piloto import destinatario
        with patch.dict("os.environ", {"FARO_PILOT_EMAIL": "faro.radar@gmail.com"}):
            self.assertEqual(destinatario(), "faro.radar@gmail.com")
        for otro in ("faro.radar+01@gmail.com", "otro@example.test"):
            with self.subTest(otro=otro), patch.dict("os.environ", {"FARO_PILOT_EMAIL": otro}):
                with self.assertRaises(ValueError):
                    destinatario()

class PrioridadComercial(unittest.TestCase):
    def test_prioridad_antes_de_reservar_y_estado_real(self):
        p=perfil_comercial(ficha(productos_estrella=["guantes de nitrilo"],
                          rubros_macro=["insumos médicos"],monto_max=50000),AHORA,PLANES)
        db=FakeDB()
        leer=db.request
        def consulta(tabla,*args,**kwargs):
            rows=leer(tabla,*args,**kwargs)
            if tabla=="faro_candidatos":
                for i,(f,titulo) in enumerate(zip(rows,["Papel","Usado guante nitrilo",
                     "Insumo médico","Guante examen de nitrilo","Guantes nitrilo",
                     "Guantes nitrilo","Guantes"])):
                    f.update(titulo=titulo,monto=60000 if i==4 else 45000,moneda="CLP",
                             region_codigo=5 if i==5 else 14)
            return rows
        db.request=consulta
        def detalle(ticket,codigo):
            r=response(ticket,codigo)
            r["payload"].update(estado={"codigo":"publicada"},convocatoria={"estado_convocatoria":"1"},
                fechas={"fecha_cierre":"2030-12-01T12:00:00Z","fecha_ultimo_cambio":"2026-11-29T12:00:00Z"},
                productos_solicitados=[{"nombre":"Guante examen","descripcion":"Nitrilo"}
                                       if codigo=="4" else {"nombre":"Gasas"}])
            return r
        fetch=Mock(side_effect=detalle)
        r=run(db,limite=2,ejecutar=True,ticket="x",perfiles=[p],fetch=fetch,ahora=AHORA)
        self.assertEqual([a.args[1] for a in fetch.call_args_list],["4","3"])
        self.assertEqual((r["pendientes"],r["descartadas"],r["coincidencias"],r["sin_senal"]),(2,4,1,1))

    def test_cambio_en_origen_y_exclusiones(self):
        from motor_alertas import vigente
        from matching_alertas import evaluar
        p=perfil_comercial(ficha(productos_estrella=["jeringas"],rubros_macro=["42"],
                          exclusiones=["veterinaria"]),AHORA,PLANES)
        f=dict(elegible_alerta=True,region_codigo=14,convocatoria="1",titulo="insumos médicos")
        self.assertFalse(vigente({"estado":{"codigo":"cancelada"}},f))
        self.assertFalse(evaluar(p,f,{"productos_solicitados":[{"nombre":"Jeringa veterinaria"}]}))
        self.assertFalse(evaluar(p,f,{"productos_solicitados":[{"nombre":"Vendas","codigo_producto":"42111111"}]}))
        self.assertTrue(evaluar(p,f,{"productos_solicitados":[{"nombre":"Jeringa de 5 ml","codigo_producto":"42142601"}]}))

    def test_rubro_y_producto_en_la_misma_linea(self):
        from perfiles_alertas import aplicar_catalogo
        from matching_alertas import evaluar
        p=perfil_comercial(ficha(productos_estrella=["jeringas","guantes de látex"],
                            rubros_macro=["Insumos médicos"]),AHORA,PLANES)
        with patch("perfiles_alertas.catalogo_faro",return_value={"insumos medicos":{"421322","421425"}}):
            aplicar_catalogo(p)
        f=dict(elegible_alerta=True,region_codigo=14,titulo="Jeringa")
        detalle={"productos_solicitados":[{"nombre":"Jeringas de cromatografía","codigo_producto":"41122001"},
                  {"nombre":"Tapas","codigo_producto":"42142511"}]}
        self.assertFalse(evaluar(p,f,detalle))
        detalle["productos_solicitados"].append({"descripcion":"CAJA DE GUANTES LATEX","codigo_producto":"42132201"})
        self.assertTrue(evaluar(p,f,detalle))

    def test_buzon_solo_lectura_y_mensaje_exacto(self):
        from entrega_piloto import confirmar_recepcion
        with patch.dict("os.environ",{"FARO_PILOT_EMAIL":"faro.radar@gmail.com","SMTP_PASSWORD":"prueba"}), \
             patch("time.sleep"), patch("imaplib.IMAP4_SSL") as imap:
            sesion=imap.return_value.__enter__.return_value
            sesion.select.return_value=("OK",[])
            sesion.uid.return_value=("OK",[b"10"])
            self.assertEqual(confirmar_recepcion("<prueba@gmail.com>"),"confirmada")
            sesion.select.assert_called_once_with("INBOX",readonly=True)
            sesion.uid.assert_called_once_with("SEARCH",None,"HEADER","Message-ID",'"<prueba@gmail.com>"')
            sesion.fetch.assert_not_called()

class PilotoCompartido(unittest.TestCase):
    def test_un_detalle_dos_reservas_aisladas_y_sin_reenvio(self):
        for compartido in (False, True):
            with self.subTest(compartido=compartido):
                self.verificar_dos_reservas(compartido)

    def verificar_dos_reservas(self,compartido):
        import hashlib
        from entrega_piloto import ciclo, ORIGEN, DESTINO_SHA256
        db=FakeDB()
        db.ids=[1]
        previo=db.request
        estados={}
        def request(tabla,method="GET",params=None,data=None,prefer=None):
            if tabla=="faro_alertas":
                cliente=params["cliente_id"][3:]
                if params["estado_entrega"]!="eq."+estados.get(cliente,"pendiente"):
                    return []
                estados[cliente]=data["estado_entrega"]
                return [data]
            return previo(tabla,method,params,data)
        db.request=request
        def detalle(ticket,codigo):
            r=response(ticket,codigo)
            r["payload"].update(estado={"codigo":"publicada"},convocatoria={"estado_convocatoria":"1"},
                fechas={"fecha_cierre":"2030-12-01T12:00:00Z","fecha_ultimo_cambio":"2026-11-29T12:00:00Z"},
                productos_solicitados=[{"nombre":"Cemento"},{"nombre":"Clavos"}])
            return r
        fetch=Mock(side_effect=detalle)
        segundo="segundo@example.test"
        lista=(DESTINO_SHA256,hashlib.sha256(segundo.encode()).hexdigest())
        perfiles=[(dict(id="a",activo=True,plan="prueba",regiones=[14],rubros=["ferretería"],
                   terminos=["cemento"]),"Contacto A",ORIGEN),
                  (dict(id="b",activo=True,plan="prueba",regiones=[14],rubros=["ferretería"],
                   terminos=["clavos"]),"Contacto B",ORIGEN if compartido else segundo)]
        def releer(rut,destino):
            return next((p,c) for p,c,d in perfiles if p["id"]==rut and d==destino)
        with patch("entrega_piloto.PERMITIDOS",lista),patch("entrega_piloto.perfil_piloto",side_effect=releer), \
             patch("entrega_piloto.run",side_effect=lambda *a,**k:run(*a,fetch=fetch,ahora=AHORA,**k)) as evaluar, \
             patch("entrega_piloto.confirmar_recepcion") as confirmar,patch("smtplib.SMTP_SSL") as smtp, \
             patch.dict("os.environ",{"CHILECOMPRA_TICKET":"test","SMTP_PASSWORD":"test"}):
            ciclo(db,perfiles,"completo")
            ciclo(db,perfiles,"entregar")
            evaluar.assert_called_once()
            fetch.assert_called_once()
            self.assertEqual(confirmar.call_count,2 if compartido else 1)
            mensajes=smtp.return_value.__enter__.return_value.send_message.call_args_list
            self.assertEqual(len(mensajes),2)
            self.assertEqual(len(db.saved),1)
            self.assertEqual(estados,{"a":"aceptada","b":"aceptada"})
            self.assertEqual(len(db.alertas),2)
            for i,llamada in enumerate(mensajes):
                msg=llamada.args[0]
                self.assertEqual(msg["To"],perfiles[i][2])
                self.assertEqual(llamada.kwargs["to_addrs"],[perfiles[i][2]])
                self.assertNotIn(perfiles[1-i][1],msg.get_body(preferencelist=("html",)).get_content())
                hoja=load_workbook(BytesIO(next(msg.iter_attachments()).get_payload(decode=True))).active
                self.assertEqual(hoja["L2"].value,["Cemento","Clavos"][i])
            self.assertNotEqual(mensajes[0].args[0]["Message-ID"],mensajes[1].args[0]["Message-ID"])

    def test_solo_perfiles_autorizados_activos_y_sin_ambiguedad(self):
        import hashlib
        from entrega_piloto import perfiles_piloto, ORIGEN, DESTINO_SHA256, EMPRESA
        segundo="segundo@example.test"
        lista=(DESTINO_SHA256,hashlib.sha256(segundo.encode()).hexdigest())
        def cliente(destino,rut,estado):
            return ficha(rut_empresa=rut,correo=destino,contacto="prueba",nombre_empresa=EMPRESA,
                        plan="gratuito",fecha_fin="2099-01-01T12:00:00Z",cobertura=[5,13],estado=estado)
        perfiles=[cliente(ORIGEN,"uno","activo"),cliente(segundo,"dos","pendiente"),
                  cliente("ajeno@example.test","otro","activo")]
        def leer(params):
            if params["select"]=="rut_empresa,correo":
                return [dict(rut_empresa=p["rut_empresa"],correo=p["correo"]) for p in perfiles]
            self.assertNotEqual(params["rut_empresa"],"eq.otro")
            return [p for p in perfiles if params["rut_empresa"]=="eq."+p["rut_empresa"]]
        with patch("entrega_piloto.cargar_planes",return_value=PLANES), patch("entrega_piloto.PERMITIDOS",lista),patch("entrega_piloto.pagina_clientes",side_effect=leer), \
                patch.dict("os.environ",{"FARO_PILOT_EMAIL":ORIGEN}):
            self.assertEqual(len(perfiles_piloto()),1)
            perfiles[1]["estado"]="activo"
            self.assertEqual([p["id"] for p,_,_ in perfiles_piloto()],["uno","dos"])
            perfiles.append(dict(cliente(segundo,"tres","activo"),plan="pro"))
            self.assertEqual([p["id"] for p,_,_ in perfiles_piloto()],["uno","dos","tres"])
            perfiles.append(dict(cliente(ORIGEN,"cuatro","activo"),plan="premium"))
            elegibles=perfiles_piloto()
            self.assertEqual([p["plan"] for p,_,_ in elegibles],["prueba","prueba","pro","premium"])
            self.assertEqual(elegibles[-1][0]["horarios"],None)
            perfiles.append(perfiles[1])
            with self.assertRaises(ValueError):
                perfiles_piloto()

    def test_relectura_valida_rut_correo_y_perfil_original(self):
        import hashlib
        from entrega_piloto import perfil_piloto, ORIGEN, EMPRESA
        original=ficha(rut_empresa="uno",correo=ORIGEN,contacto="prueba",nombre_empresa=EMPRESA,
                      plan="gratuito",fecha_fin="2099-01-01T12:00:00Z",cobertura=[5,13])
        huella=hashlib.sha256(b"uno").hexdigest()
        with patch("entrega_piloto.RUT_ORIGINAL_SHA256",huella), \
             patch("entrega_piloto.pagina_clientes",return_value=[original]) as leer:
            self.assertEqual(perfil_piloto("uno",ORIGEN,PLANES)[0]["id"],"uno")
            self.assertEqual(leer.call_args.args[0]["rut_empresa"],"eq.uno")
            with self.assertRaises(ValueError):
                perfil_piloto("otro",ORIGEN,PLANES)
            original["nombre_empresa"]="Cambió"
            with self.assertRaises(ValueError):
                perfil_piloto("uno",ORIGEN,PLANES)
            original["correo"]="ajeno@example.test"
            with self.assertRaises(ValueError):
                perfil_piloto("uno",ORIGEN,PLANES)

class EntregaAutomatica(unittest.TestCase):
    def test_ubicacion_de_entrega_y_organismo(self):
        from reporte_alertas import ubicacion
        f=dict(region_codigo=13, direccion_entrega="Avenida Uno 52, Región de Valparaíso")
        texto=ubicacion(f)
        self.assertIn("organismo comprador: Metropolitana",texto)
        self.assertIn("región de entrega distinta",texto)
        self.assertIn("Avenida Uno",texto)
        self.assertIn("por confirmar",ubicacion(dict(f,direccion_entrega="Bodega")))
        self.assertIn("sin informar",ubicacion(dict(f,direccion_entrega=None)))
        self.assertNotIn("distinta",ubicacion(dict(f,region_codigo=5)))
        f.update(codigo="TEST",titulo="Compra",convocatoria="1",fecha_cierre="2030-12-01T13:00:00Z")
        correo=preparar_correo("Prueba",[f])
        self.assertIn("Avenida Uno",correo.get_body(preferencelist=("html",)).get_content())
        hoja=load_workbook(BytesIO(next(correo.iter_attachments()).get_payload(decode=True))).active
        self.assertIn("Avenida Uno",hoja["M2"].value)

    def test_solo_el_episodio_vigente_y_su_version(self):
        from entrega_piloto import vigentes_en_radar,listas_para_entrega
        p=dict(id="demo",regiones=[5],activo=True,terminos=["aseo"],plan="prueba",horarios=PILOTO)
        f=dict(id=42,convocatoria="1",reapertura_id=8,fecha_cierre="2030-12-01T12:00:00Z",
               region_codigo=5,elegible_alerta=True,version="abc",productos_solicitados=[dict(nombre="aseo")])
        db=Mock()
        db.request.return_value=[dict(oportunidad_id=42,convocatoria=1,reapertura_id=8,plan="prueba",disponible_at="2026-11-30T12:00:00Z")]
        self.assertEqual(listas_para_entrega(db,p,[f,dict(f,reapertura_id=0),dict(f,convocatoria="2")],AHORA),[f])
        self.assertIn("disponible_at",db.request.call_args.kwargs["params"]["select"])
        db.request.return_value=[dict(f,version="otra")]
        self.assertFalse(vigentes_en_radar(db,[f]))
        db.request.return_value=[]
        self.assertFalse(vigentes_en_radar(db,[f]))

    def test_entrega_consulta_solo_detalles_vigentes(self):
        db=Mock()
        db.request.return_value=[]
        self.assertEqual(candidatos(db,region=5,solo_cache=True),[])
        filtros=db.request.call_args.kwargs["params"]
        self.assertEqual(filtros["productos_solicitados"],"not.is.null")
        self.assertEqual(filtros["region_codigo"],"eq.5")

    def test_despacha_pendiente_sin_nuevas_coincidencias(self):
        from entrega_piloto import ciclo,ORIGEN
        p=dict(id="demo",regiones=[5],activo=True,terminos=["aseo"],plan="prueba",horarios=PILOTO)
        f=dict(id=42,convocatoria="1",reapertura_id=8,fecha_cierre="2099-12-01T12:00:00Z",
               region_codigo=5,elegible_alerta=True,version="abc",productos_solicitados=[dict(nombre="aseo")])
        db=Mock()
        db.request.return_value=[dict(oportunidad_id=42,convocatoria=1,reapertura_id=8,plan="prueba",disponible_at="2026-11-30T12:00:00Z")]
        with patch("entrega_piloto.run",return_value={"errores":0,"coincidencias":0}) as motor, \
             patch("entrega_piloto.candidatos",return_value=[f]), patch("smtplib.SMTP_SSL"), \
             patch("entrega_piloto.entregar",return_value="sin oportunidades nuevas") as enviar, \
             patch.dict("os.environ",{"CHILECOMPRA_TICKET":"x","SMTP_PASSWORD":"y"}):
            ciclo(db,[(p,"Piloto",ORIGEN)],"programado")
            self.assertTrue(motor.call_args.kwargs["persistir"])
            self.assertFalse(motor.call_args.kwargs["inmediato"])
            enviar.assert_called_once()
            self.assertEqual(enviar.call_args.args[-2: ],([f],True))


class HorariosDinamicos(unittest.TestCase):
    def test_lectura_dinamica_y_preferencia_individual(self):
        filas=[dict(codigo="gratuito",inmediato=False,horarios_entrega=["10:15:00"]),
               dict(codigo="premium",inmediato=True,horarios_entrega=None)]
        with patch("perfiles_alertas.pagina_clientes",return_value=filas) as leer:
            planes=cargar_planes()
            self.assertEqual(leer.call_args.kwargs["tabla"],"planes")
            cliente=ficha(plan="gratuito",fecha_fin="2030-01-01T00:00:00Z")
            self.assertEqual(perfil_comercial(cliente,AHORA,planes)["horarios"],(time(10,15),))
            cliente["horarios_entrega"]=["17:00:00","01:00:00","09:00:00"]
            self.assertEqual(perfil_comercial(cliente,AHORA,planes)["horarios"],PILOTO)
            self.assertIsNone(perfil_comercial(ficha(),AHORA,planes)["horarios"])
            filas[0]["horarios_entrega"]=["11:15:00"]
            self.assertEqual(cargar_planes()["prueba"],(time(11,15),))

    def test_sin_configuracion_no_se_inventa_un_turno(self):
        with patch("perfiles_alertas.pagina_clientes",return_value=[]), self.assertRaises(ValueError):
            cargar_planes()
        for invalido in ([],["09:00","09:00"],["25:00"],["02:00:02"],["01:00+01:00"]):
            with self.subTest(invalido=invalido), self.assertRaises(ValueError):
                perfil_comercial(ficha(horarios_entrega=invalido),AHORA,PLANES)

    def test_tres_turnos_incluyendo_fin_de_semana_verano_e_invierno(self):
        for mes,utc in ((12,4),(7,5)):
            inicio=datetime(2026,mes,5,0,50,tzinfo=CHILE)
            p=dict(horarios=PILOTO)
            turno=proxima_entrega(p,inicio)
            self.assertEqual(turno.astimezone(timezone.utc).hour,utc)
            for hora in (1,9,17):
                self.assertEqual(turno.hour,hora)
                self.assertEqual(proxima_entrega(p,turno),turno)
                turno=proxima_entrega(p,turno+timedelta(seconds=1))
            self.assertEqual((turno.day,turno.hour),(6,1))
        inicio=datetime(2026,9,5,23,59,tzinfo=CHILE)
        self.assertEqual(proxima_entrega(p,inicio).astimezone(timezone.utc),
                         datetime(2026,9,6,4,tzinfo=timezone.utc))

    def test_reprogramacion_condicional_y_cierre(self):
        from entrega_piloto import listas_para_entrega
        p=dict(id="demo",plan="prueba",activo=True,horarios=PILOTO,regiones=[5],terminos=["aseo"])
        f=dict(id=42,convocatoria="1",reapertura_id=8,fecha_cierre="2026-12-01T03:00:00Z",
               region_codigo=5,elegible_alerta=True,productos_solicitados=[dict(nombre="aseo")])
        antes=datetime(2026,11,30,22,tzinfo=CHILE)
        cola=dict(oportunidad_id=42,convocatoria=1,reapertura_id=8,plan="prueba",disponible_at="2026-12-01T12:00:00Z")
        db=Mock()
        db.request.side_effect=[[cola],[cola]]
        self.assertEqual(listas_para_entrega(db,p,[f],antes),[])
        cambio=db.request.call_args
        self.assertEqual(cambio.args,("faro_alertas","PATCH"))
        self.assertEqual(cambio.kwargs["params"]["estado_entrega"],"eq.pendiente")
        self.assertEqual(cambio.kwargs["params"]["disponible_at"],"eq."+cola["disponible_at"])
        self.assertEqual(cambio.kwargs["data"],dict(disponible_at="2026-12-01T01:00:00-03:00"))
        db.request.side_effect=[[cola]]
        self.assertFalse(listas_para_entrega(db,p,[dict(f,fecha_cierre="2026-12-01T01:00:00Z")],antes))
        self.assertEqual(db.request.call_count,3)
        db.request.side_effect=[[dict(cola,disponible_at="2026-12-01T04:00:00Z")]]
        self.assertEqual(listas_para_entrega(db,p,[f],datetime(2026,12,1,1,12,tzinfo=CHILE)),[f])

    def test_cambio_de_plan_conserva_identidad_y_recalcula_turno(self):
        from entrega_piloto import listas_para_entrega
        ahora=datetime(2026,12,20,1,55,tzinfo=CHILE)
        perfil=dict(id="demo",plan="pro",activo=True,horarios=(time(8),time(17)),
                    regiones=[5],terminos=["aseo"])
        f=dict(id=42,convocatoria="1",reapertura_id=8,fecha_cierre="2099-12-20T18:00:00Z",
               region_codigo=5,elegible_alerta=True,productos_solicitados=[dict(nombre="aseo")])
        reserva=dict(oportunidad_id=42,convocatoria=1,reapertura_id=8,plan="prueba",
                     disponible_at="2026-12-20T12:00:00Z",estado_entrega="pendiente")
        def consulta(tabla,method="GET",params=None,data=None,prefer=None):
            self.assertEqual(tabla,"faro_alertas")
            self.assertEqual(params["cliente_id"],"eq.demo")
            self.assertEqual(params["estado_entrega"],"eq.pendiente")
            if reserva["estado_entrega"]!="pendiente":
                return []
            if method=="GET":
                self.assertNotIn("plan",params)
            else:
                self.assertEqual(method,"PATCH")
                self.assertEqual(params["plan"],"eq."+reserva["plan"])
                self.assertEqual(params["oportunidad_id"],"eq.42")
                self.assertEqual(params["convocatoria"],"eq.1")
                self.assertEqual(params["reapertura_id"],"eq.8")
                self.assertEqual(params["disponible_at"],"eq."+reserva["disponible_at"])
                self.assertNotIn("estado_entrega",data)
                reserva.update(data)
            return [reserva.copy()]
        db=Mock()
        db.request.side_effect=consulta
        self.assertEqual(listas_para_entrega(db,perfil,[f],ahora),[])
        self.assertEqual(reserva["plan"],"pro")
        self.assertEqual(reserva["disponible_at"],"2026-12-20T08:00:00-03:00")
        self.assertEqual(listas_para_entrega(db,perfil,[f],datetime(2026,12,20,8,1,tzinfo=CHILE)),[f])
        # La mejora a Premium libera la reserva ahora, sin crear una segunda.
        premium=dict(perfil,plan="premium",horarios=None)
        self.assertEqual(listas_para_entrega(db,premium,[f],ahora),[f])
        self.assertEqual(reserva["plan"],"premium")
        self.assertEqual(reserva["disponible_at"],ahora.isoformat())
        # Si baja de plan, se recalcula al próximo turno, no al inmediato anterior.
        gratuito=dict(perfil,plan="prueba",horarios=(time(9),))
        self.assertEqual(listas_para_entrega(db,gratuito,[f],ahora),[])
        self.assertEqual(reserva["plan"],"prueba")
        self.assertEqual(reserva["disponible_at"],"2026-12-20T09:00:00-03:00")
        # No se recuperan entregas ya transmitidas, inciertas, fallidas ni preparadas.
        for estado in ("aceptada","incierta","fallida","preparada"):
            reserva["estado_entrega"]=estado
            db.request.reset_mock()
            self.assertEqual(listas_para_entrega(db,premium,[f],ahora),[])
            db.request.assert_called_once()
            self.assertEqual(reserva["plan"],"prueba")

    def test_cambio_de_plan_no_mueve_alerta_cerrada_incompatible_o_vencida(self):
        from entrega_piloto import listas_para_entrega
        ahora=datetime(2026,12,20,1,55,tzinfo=CHILE)
        p=dict(id="demo",plan="pro",activo=True,horarios=(time(8),),
               regiones=[5],terminos=["aseo"])
        f=dict(id=42,convocatoria="1",reapertura_id=8,fecha_cierre="2099-12-20T18:00:00Z",
               region_codigo=5,elegible_alerta=True,productos_solicitados=[dict(nombre="aseo")])
        cola=dict(oportunidad_id=42,convocatoria=1,reapertura_id=8,plan="prueba",
                  disponible_at="2026-12-20T12:00:00Z")
        for perfil,ficha in ((p,dict(f,region_codigo=14)),(p,dict(f,fecha_cierre="2026-12-19T00:00:00Z")),
                             (dict(p,vence=datetime(2026,12,20,7,tzinfo=CHILE)),f)):
            with self.subTest(perfil=perfil,ficha=ficha):
                db=Mock()
                db.request.return_value=[cola]
                self.assertEqual(listas_para_entrega(db,perfil,[ficha],ahora),[])
                db.request.assert_called_once()

    def test_cambio_a_premium_entrega_una_vez_con_plan_vigente(self):
        from entrega_piloto import ciclo, ORIGEN
        class Reloj(datetime):
            @classmethod
            def now(cls,tz=None):
                return datetime(2026,12,20,1,55,tzinfo=CHILE).astimezone(tz)
        p=dict(id="demo",plan="premium",activo=True,horarios=None,regiones=[5],terminos=["aseo"])
        f=dict(id=42,codigo="TEST",titulo="Aseo",version="abc",convocatoria="1",
               reapertura_id=8,fecha_cierre="2099-12-20T18:00:00Z",region_codigo=5,elegible_alerta=True,
               productos_solicitados=[dict(nombre="aseo")])
        cola=dict(oportunidad_id=42,convocatoria=1,reapertura_id=8,plan="prueba",
                  disponible_at="2026-12-20T12:00:00Z",estado_entrega="pendiente")
        def consulta(tabla,method="GET",params=None,data=None,prefer=None):
            if tabla=="faro_candidatos":
                return [f]
            self.assertEqual(tabla,"faro_alertas")
            self.assertEqual(params["cliente_id"],"eq.demo")
            if params["estado_entrega"]!="eq."+cola["estado_entrega"]:
                return []
            if "plan" in params:
                self.assertEqual(params["plan"],"eq."+cola["plan"])
            if method=="PATCH":
                if data.get("estado_entrega")=="preparada":
                    self.assertEqual(params["plan"],"eq.premium")
                    self.assertTrue(params["disponible_at"].startswith("lte."))
                    self.assertEqual(cola["plan"],"premium")
                cola.update(data)
            return [cola.copy()]
        db=Mock()
        db.request.side_effect=consulta
        pilotos=[(p,"Piloto",ORIGEN)]
        with patch("entrega_piloto.datetime",Reloj),patch("entrega_piloto.candidatos",return_value=[f]), \
             patch("entrega_piloto.perfil_piloto",return_value=(p,"Piloto")),patch("entrega_piloto.confirmar_recepcion"), \
             patch("entrega_piloto.run") as motor,patch("smtplib.SMTP_SSL") as smtp, \
             patch.dict("os.environ",{"SMTP_PASSWORD":"test"}):
            ciclo(db,pilotos,"cola")
            ciclo(db,pilotos,"cola")
            smtp.return_value.__enter__.return_value.send_message.assert_called_once()
            self.assertEqual((cola["plan"],cola["estado_entrega"]),("premium","aceptada"))
            motor.assert_not_called()

    def test_cambio_concurrente_no_permite_entrega(self):
        from entrega_piloto import listas_para_entrega
        ahora=datetime(2026,12,20,1,55,tzinfo=CHILE)
        p=dict(id="demo",plan="premium",activo=True,horarios=None,regiones=[5],terminos=["aseo"])
        f=dict(id=42,convocatoria="1",reapertura_id=8,fecha_cierre="2099-12-20T18:00:00Z",
               region_codigo=5,elegible_alerta=True,productos_solicitados=[dict(nombre="aseo")])
        cola=dict(oportunidad_id=42,convocatoria=1,reapertura_id=8,plan="prueba",
                  disponible_at="2026-12-20T12:00:00Z")
        db=Mock()
        db.request.side_effect=[[cola],[]]
        with self.assertRaises(RuntimeError):
            listas_para_entrega(db,p,[f],ahora)

    def test_madrugada_solo_cola_sin_ingesta_ni_detalle(self):
        from entrega_piloto import ciclo,ORIGEN
        p=dict(id="demo",plan="prueba",activo=True,horarios=PILOTO,regiones=[5],terminos=["aseo"])
        db=Mock()
        db.request.return_value=[]
        with patch("entrega_piloto.run") as motor,patch("entrega_piloto.candidatos",return_value=[]) as cache, \
             patch("smtplib.SMTP_SSL") as smtp:
            ciclo(db,[(p,"Prueba",ORIGEN)],"cola")
            motor.assert_not_called()
            cache.assert_called_once_with(db,perfiles=[p],solo_cache=True)
            smtp.assert_not_called()

    def test_entrega_una_vez_a_la_una_y_reintento_sin_duplicado(self):
        from entrega_piloto import ciclo,ORIGEN
        class Reloj(datetime):
            instante = datetime(2026,12,15,0,59,tzinfo=CHILE)
            @classmethod
            def now(cls,tz=None):
                return cls.instante.astimezone(tz)
        perfil = dict(id="demo",activo=True,plan="prueba",regiones=[5],
                      terminos=["aseo"],horarios=PILOTO)
        ficha = dict(id=1,version="abc",codigo="FICTICIA",titulo="Aseo",region_codigo=5,
                     fecha_cierre="2026-12-15T02:00:00Z",convocatoria="1",elegible_alerta=True,
                     productos_solicitados=[dict(nombre="servicios de aseo")])
        alerta = dict(oportunidad_id=1,convocatoria=1,reapertura_id=0,
                      disponible_at="2026-12-15T04:00:00Z",plan="prueba",estado_entrega="pendiente")
        def request(tabla,method="GET",params=None,data=None,prefer=None):
            if tabla=="faro_candidatos":
                return [ficha]
            self.assertEqual(tabla,"faro_alertas")
            if params["estado_entrega"]!="eq."+alerta["estado_entrega"]:
                return []
            if method=="PATCH":
                if data["estado_entrega"]=="preparada":
                    self.assertTrue(params["disponible_at"].startswith("lte."))
                    self.assertEqual(params["plan"],"eq."+alerta["plan"])
                alerta.update(data)
            return [alerta.copy()]
        db=Mock()
        db.request.side_effect=request
        pilotos=[(perfil,"Piloto",ORIGEN)]
        with patch("entrega_piloto.datetime",Reloj),patch("entrega_piloto.run") as motor, \
             patch("entrega_piloto.perfil_piloto",return_value=(perfil,"Piloto")), \
             patch("entrega_piloto.confirmar_recepcion",return_value="simulada"), \
             patch.dict("os.environ",{"SMTP_PASSWORD":"simulada"}),patch("smtplib.SMTP_SSL") as smtp:
            ciclo(db,pilotos,"cola")
            smtp.assert_not_called()
            Reloj.instante+=timedelta(minutes=1)
            ciclo(db,pilotos,"cola")
            Reloj.instante+=timedelta(minutes=20)
            ciclo(db,pilotos,"cola")
            motor.assert_not_called()
            self.assertEqual(alerta["estado_entrega"],"aceptada")
            smtp.return_value.__enter__.return_value.send_message.assert_called_once()

    def test_429_de_detalle_no_bloquea_smtp_programado(self):
        from entrega_piloto import ciclo,ORIGEN
        from urllib.error import HTTPError
        from io import StringIO
        perfil=dict(id="demo",activo=True,plan="prueba",regiones=[5],terminos=["aseo"],horarios=PILOTO)
        vigente=dict(id=1,version="abc",codigo="FICTICIA",titulo="Aseo",region_codigo=5,
                     fecha_cierre="2099-12-15T02:00:00Z",convocatoria="1",elegible_alerta=True,
                     productos_solicitados=[dict(nombre="servicios de aseo")])
        pendiente=dict(vigente,id=2,codigo="OTRA",productos_solicitados=None)
        alerta=dict(oportunidad_id=1,convocatoria=1,reapertura_id=0,
                    disponible_at="2026-01-01T04:00:00Z",plan="prueba",estado_entrega="pendiente")
        def consulta(tabla,method="GET",params=None,data=None,prefer=None):
            if tabla=="faro_candidatos":
                return [vigente,pendiente] if params["id"].startswith("gt.") else [vigente]
            if tabla=="rpc/faro_encolar":
                return False
            if tabla=="rpc/faro_api_tomar":
                self.assertEqual(data["p_id"],2)
                return {"turno":"prueba"}
            if tabla=="rpc/faro_api_cerrar":
                self.assertEqual(data["p_estado"],429)
                return {"esperar":120,"hasta":"luego"}
            self.assertEqual(tabla,"faro_alertas")
            self.assertEqual(params["estado_entrega"],"eq."+alerta["estado_entrega"])
            if data:
                alerta.update(data)
            return [alerta.copy()]
        db=Mock()
        db.request.side_effect=consulta
        fallo=HTTPError("test",429,"",{"Retry-After":"dato_privado"},None)
        with patch("motor_alertas.obtener_json",side_effect=fallo) as pedir, \
             patch("entrega_piloto.perfil_piloto",return_value=(perfil,"Piloto")), \
             patch("entrega_piloto.confirmar_recepcion",return_value="simulada"), \
             patch.dict("os.environ",{"CHILECOMPRA_TICKET":"dato_privado","SMTP_PASSWORD":"simulada"}), \
             patch("smtplib.SMTP_SSL") as smtp,patch("sys.stdout",new_callable=StringIO) as salida:
            ciclo(db,[(perfil,"Piloto",ORIGEN)],"programado")
            pedir.assert_called_once()
            smtp.return_value.__enter__.return_value.send_message.assert_called_once()
            self.assertEqual(alerta["estado_entrega"],"aceptada")
            self.assertIn('"estado": "parcial"',salida.getvalue())
            self.assertIn('"alertas_aceptadas": 1',salida.getvalue())
            self.assertNotIn("dato_privado",salida.getvalue())

