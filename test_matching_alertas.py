import unittest
from matching_alertas import evaluar, codigo_coincide, clave_alerta, prioridad, normalizar, palabras

class MatchingTest(unittest.TestCase):
    def test_prefijos(self):
        for f in ("52","5215","521515","52151502"):
            self.assertTrue(codigo_coincide("52151502",f))
        self.assertFalse(codigo_coincide("52151502","52151503"))
        self.assertFalse(codigo_coincide("52151502",""))
    def test_perfil(self):
        p={"activo":True,"regiones":[14],"unspsc":["521515"],"excluir":["plástico"]}
        o={"elegible_alerta":True,"region_codigo":14,"titulo":"Compra"}
        d={"productos_solicitados":[{"codigo_producto":"52151502","nombre":"Cartón"}]}
        self.assertTrue(evaluar(p,o,d))
        self.assertFalse(evaluar(p,dict(o,region_codigo=13),d))
        self.assertFalse(evaluar(p,dict(o,elegible_alerta=False),d))
        self.assertFalse(evaluar(p,o,dict(d,descripcion="PLASTICO")))
    def test_segundo_llamado(self):
        self.assertNotEqual(clave_alerta("piloto",1,1),clave_alerta("piloto",1,2))
        with self.assertRaises(ValueError):
            clave_alerta("piloto",1,None)

    def test_tokens_cache_no_comparte_mutaciones(self):
        texto="CÁBLES, enchufes y gas"
        esperado={"cable","enchufe","gas"}
        primera=palabras(texto)
        self.assertEqual(primera,esperado)
        primera.clear()
        self.assertEqual(palabras(texto),esperado)
        self.assertEqual(normalizar(None),"")
        self.assertEqual(palabras(123),{"123"})

    def test_cache_texto_largo_y_limites(self):
        from matching_alertas import _normalizar_cache, _palabras_cache, _codigo_coincide_cache
        largo="eléctrico "*1000
        antes=(_normalizar_cache.cache_info().currsize,_palabras_cache.cache_info().currsize)
        self.assertEqual(palabras(largo),{"electrico"})
        self.assertEqual(antes,(_normalizar_cache.cache_info().currsize,_palabras_cache.cache_info().currsize))
        for i in range(2200):
            palabras(f"cable {i}")
        for cache in (_normalizar_cache,_palabras_cache,_codigo_coincide_cache):
            self.assertLessEqual(cache.cache_info().currsize,cache.cache_info().maxsize)
        self.assertFalse(codigo_coincide("１２３４５６７８","１２"))
        self.assertTrue(codigo_coincide(52151502,52))

    def test_cache_no_conserva_decisiones_comerciales(self):
        p=dict(activo=True,regiones=[14],terminos=["cable"],excluir=[])
        o=dict(elegible_alerta=True,region_codigo=14,titulo="Compra de cable")
        d=dict(productos_solicitados=[dict(nombre="Cable eléctrico")])
        self.assertEqual(prioridad(p,o),4)
        self.assertTrue(evaluar(p,o,d))
        p["terminos"]=["enchufe"]
        self.assertFalse(evaluar(p,o,d))
        d["productos_solicitados"][0]["nombre"]="Enchufe eléctrico"
        self.assertTrue(evaluar(p,o,d))
        p["excluir"].append("eléctrico")
        self.assertFalse(evaluar(p,o,d))
        self.assertEqual(prioridad(p,dict(o,region_codigo=13)),-1)

if __name__=="__main__":
    unittest.main()
