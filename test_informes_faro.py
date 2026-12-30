import unittest
import smtplib
from unittest.mock import Mock,patch
from entrega_piloto import entregar
from informes_faro import clave_lote

class Informes(unittest.TestCase):
    def test_clave_estable(self):
        a=dict(id=9,convocatoria="1")
        b=dict(id=10,convocatoria=2,reapertura_id=3)
        self.assertEqual(clave_lote([a,b]),clave_lote([b,a]))
        self.assertNotEqual(clave_lote([a]),clave_lote([a,b]))
        with self.assertRaises(ValueError):
            clave_lote([a,a])

    def ejecutar(self, smtp_error=None, reserva_error=None, final_error=None, inicio=True, valoracion=False, token_error=None):
        perfil=dict(id="test",activo=True,plan="prueba",regiones=[5,13],terminos=["aseo"])
        f=dict(id=1,version="abc",codigo="FICTICIA",titulo="aseo",region_codigo=5,
               fecha_cierre="2099-01-01T15:00:00Z",convocatoria="1",elegible_alerta=True,
               productos_solicitados=[dict(nombre="servicios de aseo")])
        estado=["pendiente"]
        def request(tabla, metodo="GET", params=None,data=None,prefer=None):
            if tabla=="faro_candidatos": return [f]
            if tabla.startswith("rpc/"): return True
            if params["estado_entrega"]!="eq."+estado[-1]: return []
            estado.append(data["estado_entrega"])
            return [f]
        db,smtp=Mock(),Mock()
        db.request.side_effect=request
        smtp.send_message.side_effect=smtp_error
        with patch.dict("os.environ",{"FARO_INFORMES":"1","FARO_VALORACION_INFORMES":"1" if valoracion else "0"}), \
             patch("entrega_piloto.destinatario",return_value="piloto@example.test"), \
             patch("entrega_piloto.candidatos",return_value=[f]), \
             patch("entrega_piloto.perfil_piloto",return_value=(perfil,"Mónica")), \
             patch("entrega_piloto.informes_faro.reservar",return_value=42,side_effect=reserva_error) as reservar, \
             patch("entrega_piloto.informes_faro.reservar_token_valoracion",return_value="a"*43,side_effect=token_error) as token, \
             patch("entrega_piloto.informes_faro.iniciar",return_value=inicio) as iniciar, \
             patch("entrega_piloto.informes_faro.finalizar",side_effect=final_error) as finalizar:
            if smtp_error or reserva_error or final_error or not inicio:
                with self.assertRaises(Exception):
                    entregar(db,perfil,"Mónica",smtp)
            else:
                self.assertTrue(entregar(db,perfil,"Mónica",smtp).startswith("aceptada "))
            self.assertEqual(entregar(db,perfil,"Mónica",smtp),"sin oportunidades nuevas")
            reservar.assert_called_once()
            if valoracion and not reserva_error:
                token.assert_called_once_with(reservar.call_args.args[1])
            else:
                token.assert_not_called()
            if reserva_error or not inicio:
                smtp.send_message.assert_not_called()
                finalizar.assert_not_called()
                if reserva_error: iniciar.assert_not_called()
            else:
                smtp.send_message.assert_called_once()
                mensaje=smtp.send_message.call_args.args[0]
                self.assertIn("Informe N.º 000042",mensaje.get_body(preferencelist=("html",)).get_content())
                self.assertIn("Informe N.º 000042",mensaje.get_body(preferencelist=("plain",)).get_content())
                self.assertEqual("valoracion-informe.html" in mensaje.get_body(preferencelist=("html",)).get_content(), valoracion and token_error is None)
                self.assertEqual(str(mensaje["Message-ID"]),reservar.call_args.args[1])
                if isinstance(smtp_error,smtplib.SMTPServerDisconnected):
                    finalizar.assert_not_called()
                else:
                    finalizar.assert_called_once()
                    self.assertEqual(finalizar.call_args.args[2],"fallido" if smtp_error else "aceptado")
        return estado[-1]

    def test_aceptado(self): self.assertEqual(self.ejecutar(),"aceptada")
    def test_reserva_perdida(self): self.assertEqual(self.ejecutar(reserva_error=TimeoutError()),"preparada")
    def test_intento_denegado(self): self.assertEqual(self.ejecutar(inicio=False),"preparada")
    def test_smtp_incierto(self): self.assertEqual(self.ejecutar(smtp_error=smtplib.SMTPServerDisconnected()),"incierta")
    def test_smtp_fallido(self): self.assertEqual(self.ejecutar(smtp_error=smtplib.SMTPDataError(550,b"rejected")),"fallida")
    def test_confirmacion_perdida(self): self.assertEqual(self.ejecutar(final_error=TimeoutError()),"incierta")
    def test_valoracion_reservada(self):
        self.assertEqual(self.ejecutar(valoracion=True),"aceptada")
    def test_valoracion_fallida_no_bloquea_entrega(self):
        self.assertEqual(self.ejecutar(valoracion=True,token_error=TimeoutError()),"aceptada")
