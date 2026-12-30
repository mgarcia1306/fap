import hashlib
from datetime import datetime
from html.parser import HTMLParser
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from openpyxl import load_workbook
import informes_faro
from motor_alertas import detalle_minimo
from reporte_alertas import preparar_correo, monto_formateado

SOCIAL="considera_requisitos_impacto_social_economico"
AMBIENTE="considera_requisitos_medioambientales"
TOKEN="a"*43

def ficha(**changes):
    f=dict(codigo="FICTICIA-1",titulo="Cemento <seguro>",region_codigo=5,
        fecha_cierre="2030-12-01T13:30:00+00:00",fecha_publicacion="2030-11-30T09:15:00Z",
        convocatoria=1,monto=1500000.0,moneda="CLP", organismo="Organismo ficticio",
        descripcion="Solicitud <script>",proveedores_participantes=0)
    f.update(changes)
    return f

def html(filas,**opts):
    msg=preparar_correo("Cliente <Demo>",filas,**opts)
    return msg,msg.get_body(preferencelist=("html",)).get_content()

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links=[]
    def handle_starttag(self,tag, attrs):
        if tag=="a":
            self.links.append(dict(attrs).get("href",""))

class CorreoFormatoValoracion(TestCase):
    def test_resumen_nombres_folio_fechas_y_singular(self):
        _,text=html([ficha()],numero_informe=23)
        for x in ("Valparaíso","1 oportunidad","oportunidad encontrada","Informe N.º 000023",
                  "01-12-2030 · 13:30","30-11-2030 · 09:15","$1.500.000 CLP","Primer llamado",
                  "&lt;Demo&gt;","&lt;script&gt;","© FARO"):
            self.assertIn(x,text)
        self.assertNotIn("{{",text)
        self.assertNotIn("Las oportunidades coinciden con mis rubros.",text)
        self.assertNotIn("valoracion-informe.html",text)
    def test_monto_decimal_ausente_y_cero(self):
        self.assertEqual(monto_formateado("12345.67","USD"),"12.345,67 USD")
        self.assertEqual(monto_formateado(0,"CLP"),"$0 CLP")
        self.assertEqual(monto_formateado(None,"CLP"),"No disponible")
        self.assertEqual(monto_formateado(float("nan"),"CLP"),"No disponible")
    def test_impacts_true_only_html_and_excel(self):
        msg,text=html([ficha(**{SOCIAL:True,AMBIENTE:False})])
        self.assertIn("Considera requisitos de impacto social y económico",text)
        self.assertNotIn("Considera requisitos medioambientales",text)
        wb=load_workbook(BytesIO(next(msg.iter_attachments()).get_payload(decode=True)))
        self.assertIn("impacto social",wb.active["N2"].value)
        self.assertNotIn("medioambientales",wb.active["N2"].value)
        for flags in ({},{SOCIAL:"true",AMBIENTE:1},{SOCIAL:False,AMBIENTE:None}):
            _,t=html([ficha(**flags)])
            self.assertNotIn("Considera requisitos",t)
        _,t=html([ficha(**{AMBIENTE:True})])
        self.assertIn("Considera requisitos medioambientales",t)
    def test_detail_flags_strict_no_inference(self):
        p=dict(codigo="C",productos_solicitados=[],flags={SOCIAL:True,AMBIENTE:False})
        r=detalle_minimo(dict(success="OK",payload=p),"C")
        self.assertIs(r[SOCIAL],True);self.assertIs(r[AMBIENTE],False)
        p["flags"]={SOCIAL:"true",AMBIENTE:0}
        r=detalle_minimo(dict(success="OK",payload=p),"C")
        self.assertNotIn(SOCIAL,r);self.assertNotIn(AMBIENTE,r)
    def test_semáforo_valid_links_and_plain_text(self):
        msg,text=html([ficha(),ficha(region_codigo=13)],numero_informe=42,token_valoracion=TOKEN)
        parser=Links();parser.feed(text)
        links=[x for x in parser.links if "valoracion-informe.html" in x]
        self.assertEqual(links,[f"https://faro-testing.web.app/valoracion-informe.html#v={v}&t={TOKEN}" for v in (1,2,3)])
        for url in links:
            self.assertIn(url,msg.get_body(preferencelist=("plain",)).get_content())
        self.assertIn("Medianamente satisfecho",text)
        self.assertIn("Metropolitana",text)
        self.assertIsNone(msg["To"])
    def test_rechaza_token_sin_folio_o_inyeccion(self):
        for kwargs in (dict(token_valoracion=TOKEN),dict(numero_informe=1,token_valoracion="'<&")):
            with self.assertRaises(ValueError):
                html([ficha()],**kwargs)
    @patch("informes_faro.rpc",return_value=True)
    def test_reserva_envia_solo_hash(self,rpc):
        token=informes_faro.reservar_token_valoracion("<ficticio@example.invalid>")
        self.assertEqual(len(token),43)
        rpc.assert_called_once_with("faro_informe_token_reservar",dict(p_mensaje="<ficticio@example.invalid>",p_hash=hashlib.sha256(token.encode()).hexdigest()))
        self.assertNotIn(token,str(rpc.call_args))
    @patch("informes_faro.rpc",return_value=False)
    def test_reserva_no_confirmada(self,rpc):
        with self.assertRaises(RuntimeError):
            informes_faro.reservar_token_valoracion("<ficticio@example.invalid>")
