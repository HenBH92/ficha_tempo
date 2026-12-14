import unittest
from unittest.mock import patch
from urllib.parse import quote

from playwright.sync_api import sync_playwright

import advwin


def linha_pasta(codigo, destino=None):
    link = '' if destino is None else (
        f'<a title="Ficha-Tempo" href="javascript:openFramebox(\'{destino}\')">+</a>'
    )
    return f'<tr class="dx-data-row"><td role="gridcell">{codigo}</td><td>{link}</td></tr>'


class FormularioAberto(Exception):
    pass


class BuscaPastaTest(unittest.TestCase):
    codigo = "TESTE-0001"
    destino = "/ficha-tempo/criar/pasta/VEVTVEUtMDAwMQ=="
    outro_destino = "/ficha-tempo/criar/pasta/VEVTVEUtMDAwMTA="

    @classmethod
    def setUpClass(cls):
        playwright = cls.enterClassContext(sync_playwright())
        cls.browser = cls.enterClassContext(playwright.chromium.launch(channel="chrome"))

    def setUp(self):
        contexto = self.enterContext(self.browser.new_context())
        self.pagina = contexto.new_page()

    def buscar_pasta(self, favoritos, resultados):
        html = f"""
            <script>function openFramebox(destino) {{ window.destinoAberto = destino }}</script>
            <select id="campoTemplate"><option>Codigo_Comp</option></select>
            <select id="operadorTemplate"><option>igual</option></select>
            <input id="pesquisaTemplate">
            <button id="btnPesquisaTemplate" onclick="window.buscaExecutada = true; resultado.hidden = false">
                Buscar
            </button>
            <table><tbody>{favoritos}</tbody></table>
            <table id="resultado" hidden><tbody>{resultados}</tbody></table>
        """
        with patch.dict(advwin.URLS_AREA, Trabalhista="data:text/html;charset=utf-8," + quote(html)):
            with patch.object(advwin, "_preencher_data", side_effect=FormularioAberto):
                advwin.lancar_horas(self.pagina, self.codigo, "01/01/2026", "Teste local", "0:15")

    def test_abre_pasta_favoritada_sem_disparar_busca(self):
        pasta = linha_pasta(self.codigo, self.destino)
        outra = linha_pasta(self.codigo + "0", self.outro_destino)
        with self.assertRaises(FormularioAberto):
            self.buscar_pasta(outra + pasta, pasta)
        self.pagina.wait_for_function("() => window.destinoAberto !== undefined", timeout=2000)
        self.assertEqual(self.pagina.evaluate("window.destinoAberto"), self.destino)
        self.assertIsNone(self.pagina.evaluate("window.buscaExecutada"))

    def test_abre_resultado_unico_mesmo_com_outra_pasta_favorita(self):
        favorita = linha_pasta(self.codigo + "0", self.outro_destino)
        with self.assertRaises(FormularioAberto):
            self.buscar_pasta(favorita, linha_pasta(self.codigo, self.destino))
        self.pagina.wait_for_function("() => window.destinoAberto !== undefined", timeout=2000)
        self.assertEqual(self.pagina.evaluate("window.destinoAberto"), self.destino)
        self.assertTrue(self.pagina.evaluate("window.buscaExecutada"))
        self.assertEqual(self.pagina.locator("#pesquisaTemplate").input_value(), self.codigo)

    def test_abre_resultados_repetidos_mesmo_com_links_separados_do_codigo(self):
        acao = linha_pasta("", self.destino).replace(' title="Ficha-Tempo"', '')
        with self.assertRaises(FormularioAberto):
            self.buscar_pasta("", linha_pasta(self.codigo) + acao + acao)
        self.pagina.wait_for_function("() => window.destinoAberto !== undefined", timeout=2000)
        self.assertEqual(self.pagina.evaluate("window.destinoAberto"), self.destino)
        self.assertTrue(self.pagina.evaluate("window.buscaExecutada"))

    def test_bloqueia_quando_so_outra_pasta_tem_link(self):
        favorita = linha_pasta(self.codigo + "0", self.outro_destino)
        with self.assertRaisesRegex(RuntimeError, "Nenhuma pasta encontrada"):
            self.buscar_pasta(favorita, linha_pasta(self.codigo))
        self.assertIsNone(self.pagina.evaluate("window.destinoAberto"))
