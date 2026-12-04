"""Lançamento retroativo em lote no AdvWin, lendo linhas já preenchidas numa cópia da
planilha modelo retroativa (gerar_modelo, aba "Ficha-tempo": só Data, Pasta, Descrição e
Horas). Cada linha processada com sucesso é marcada na própria planilha (coluna "Status
AdvWin"), pra permitir reabrir o mesmo arquivo sem lançar a mesma linha duas vezes - o
AdvWin não permite desfazer um lançamento."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import planilha

ABA = "Ficha-tempo"
LINHA_CABECALHO = 2
PRIMEIRA_LINHA = 3
DATA, PASTA, DESCRICAO, HORAS = "Data", "Pasta", "Descrição", "Horas"
CABECALHO_STATUS = "Status AdvWin"
PREFIXO_SUCESSO = "Lançado em"
LINHAS_MODELO = 500  # linhas com formato e lista de pastas no modelo gerado


@dataclass
class LinhaRetroativa:
    linha: int
    pasta: str
    data: str
    descricao: str
    horas_texto: str
    cliente: str
    parte_representada: str = ""  # não vem da planilha - escolhida na prévia (retro_preview)


def _texto_data(valor) -> str:
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%d/%m/%Y")
    return str(valor).strip()


def _texto_horas(valor) -> str:
    """"Horas" (coluna 8) pode voltar do Excel como time, timedelta ou fração de dia,
    dependendo do formato da célula - normaliza tudo pra "h:mm"."""
    if valor is None:
        return ""
    if isinstance(valor, timedelta):
        minutos = round(valor.total_seconds() / 60)
    elif isinstance(valor, time):
        minutos = valor.hour * 60 + valor.minute
    elif isinstance(valor, (int, float)):
        minutos = round(valor * 24 * 60)
    else:
        return str(valor).strip()
    return f"{minutos // 60}:{minutos % 60:02d}"


def _colunas(ws) -> dict[str, int]:
    """Colunas achadas pelo cabeçalho (linha 2), não pela posição: assim o modelo enxuto e
    cópias já preenchidas do modelo antigo (Data na 2, Horas na 8, status na 17) leem certo.
    Status ausente vai pra primeira coluna depois do último cabeçalho."""
    colunas = {str(c.value).strip(): c.column for c in ws[LINHA_CABECALHO] if c.value not in (None, "")}
    faltando = [nome for nome in (DATA, PASTA, DESCRICAO, HORAS) if nome not in colunas]
    if faltando:
        raise ValueError(f"planilha fora do modelo - faltam as colunas {', '.join(faltando)} na linha 2. "
                         "Baixe a planilha modelo de novo pelo app.")
    colunas.setdefault(CABECALHO_STATUS, max(colunas.values()) + 1)
    return colunas


def ler_linhas_pendentes(caminho: Path) -> list[LinhaRetroativa]:
    """Linhas com Data preenchida (mesmo critério de fim-de-dados de planilha.py) que ainda
    não têm marca de sucesso na coluna de status - linhas com erro numa tentativa anterior
    entram de novo, pra dar chance de corrigir e reprocessar."""
    wb = openpyxl.load_workbook(caminho, data_only=True)
    ws = wb[ABA]
    col = _colunas(ws)

    def texto(linha: int, nome: str) -> str:  # Cliente só existe no modelo antigo
        return str(ws.cell(linha, col[nome]).value or "").strip() if nome in col else ""

    linhas = []
    linha = PRIMEIRA_LINHA
    while ws.cell(linha, col[DATA]).value not in (None, ""):
        status = ws.cell(linha, col[CABECALHO_STATUS]).value
        if not (isinstance(status, str) and status.startswith(PREFIXO_SUCESSO)):
            linhas.append(LinhaRetroativa(
                linha=linha,
                pasta=texto(linha, PASTA),
                data=_texto_data(ws.cell(linha, col[DATA]).value),
                descricao=texto(linha, DESCRICAO),
                horas_texto=_texto_horas(ws.cell(linha, col[HORAS]).value),
                cliente=texto(linha, "Cliente"),
            ))
        linha += 1
    wb.close()
    return linhas


def marcar_linha(caminho: Path, linha: int, texto_status: str) -> None:
    """Reabre e salva a planilha pra cada linha - garante que o progresso fica gravado em
    disco mesmo se o app fechar no meio do lote."""
    wb = openpyxl.load_workbook(caminho)
    ws = wb[ABA]
    col_status = _colunas(ws)[CABECALHO_STATUS]
    ws.cell(LINHA_CABECALHO, col_status, CABECALHO_STATUS)
    ws.cell(linha, col_status, texto_status)
    wb.save(caminho)
    wb.close()


def gerar_modelo(destino: Path) -> None:
    """Planilha modelo só com as colunas que o lançamento retroativo consome. Gerada na hora
    a partir da lista de pastas do modelo principal (aquivo_modelo.xlsx), pra não ter um
    segundo arquivo de listas que desatualiza."""
    origem = openpyxl.load_workbook(planilha.CAMINHO_MODELO, read_only=True)
    pastas = [c[0].value for c in origem["Pasta"].iter_rows(min_col=1, max_col=1) if c[0].value]
    origem.close()

    wb = openpyxl.Workbook()
    ws = wb.worksheets[0]
    ws.title = ABA
    ws["A1"] = ("Preencha a partir da linha 3 (uma linha por lançamento). Data: dd/mm/aaaa - "
                "Horas: h:mm. Não altere a linha 2. A coluna Status AdvWin é preenchida pelo app.")
    ws["A1"].font = Font(italic=True, color="666666")
    negrito = Font(bold=True)
    for coluna, (nome, largura, formato) in enumerate([
        (DATA, 14, "dd/mm/yyyy"), (PASTA, 22, "@"), (DESCRICAO, 60, "General"),
        (HORAS, 10, "[h]:mm"), (CABECALHO_STATUS, 40, "General"),
    ], start=1):
        ws.cell(LINHA_CABECALHO, coluna, nome).font = negrito
        ws.column_dimensions[get_column_letter(coluna)].width = largura
        for linha in range(PRIMEIRA_LINHA, PRIMEIRA_LINHA + LINHAS_MODELO):
            ws.cell(linha, coluna).number_format = formato
    ws.freeze_panes = "A3"

    aba_pastas = wb.create_sheet("Pasta")
    aba_pastas.sheet_state = "hidden"
    for i, pasta in enumerate(pastas, start=1):
        aba_pastas.cell(i, 1, pasta)
    # Lista só como sugestão (showErrorMessage=False aceita qualquer código): a lista do
    # modelo não tem as pastas novas, e quem confere se a pasta existe é o próprio AdvWin.
    validacao = DataValidation(type="list", formula1=f"Pasta!$A$1:$A${len(pastas)}",
                               showErrorMessage=False)
    validacao.add(f"B{PRIMEIRA_LINHA}:B{PRIMEIRA_LINHA + LINHAS_MODELO - 1}")
    ws.add_data_validation(validacao)
    wb.save(destino)


def _demo():
    import os
    import shutil
    import tempfile

    tmp = Path(tempfile.gettempdir()) / "ficha_tempo_retroativo_teste.xlsx"
    if tmp.exists():
        os.remove(tmp)
    shutil.copy(planilha.CAMINHO_MODELO, tmp)

    linha_base = {
        "data": date(2026, 8, 10),
        "cliente": "Cliente Teste",
        "pasta": "123VT-CIV-0001.01",
        "descricao": "teste retroativo",
        "horas": timedelta(minutes=30),
        "horas_cobraveis": timedelta(minutes=35),
    }
    planilha.inserir_linhas([linha_base, linha_base], caminho_saida_arquivo=tmp)

    pendentes = ler_linhas_pendentes(tmp)
    assert len(pendentes) == 2, pendentes
    assert pendentes[0].pasta == "123VT-CIV-0001.01"
    assert pendentes[0].data == "10/08/2026"
    assert pendentes[0].horas_texto == "0:30"  # coluna "Horas" (8), não a cobrável (9)

    marcar_linha(tmp, pendentes[0].linha, "Lançado em 24/08/2026 10:00")
    marcar_linha(tmp, pendentes[1].linha, "Erro: pasta não encontrada")

    restantes = ler_linhas_pendentes(tmp)
    assert len(restantes) == 1  # a marcada como erro volta a aparecer; a de sucesso não
    assert restantes[0].linha == pendentes[1].linha
    wb = openpyxl.load_workbook(tmp)
    assert wb[ABA].cell(LINHA_CABECALHO, 17).value == CABECALHO_STATUS  # modelo antigo: status na 17
    wb.close()
    os.remove(tmp)

    # Modelo enxuto gerado pelo app: colunas Data, Pasta, Descrição, Horas, Status.
    gerar_modelo(tmp)
    wb = openpyxl.load_workbook(tmp)
    ws = wb[ABA]
    assert [c.value for c in ws[LINHA_CABECALHO]] == [DATA, PASTA, DESCRICAO, HORAS, CABECALHO_STATUS]
    assert wb["Pasta"].max_row > 1000
    for coluna, valor in enumerate([date(2026, 8, 11), "123VT-CIV-0001.01", "novo modelo", time(1, 15)], start=1):
        ws.cell(PRIMEIRA_LINHA, coluna, valor)
    wb.save(tmp)
    wb.close()
    (item,) = ler_linhas_pendentes(tmp)
    assert (item.data, item.pasta, item.horas_texto, item.cliente) == ("11/08/2026", "123VT-CIV-0001.01", "1:15", "")
    marcar_linha(tmp, item.linha, "Lançado em 24/08/2026 10:00")
    assert ler_linhas_pendentes(tmp) == []
    wb = openpyxl.load_workbook(tmp)
    assert str(wb[ABA].cell(item.linha, 5).value).startswith(PREFIXO_SUCESSO)
    wb.close()
    os.remove(tmp)

    # Planilha sem as colunas obrigatórias: erro claro, nunca ler coluna errada.
    wb = openpyxl.Workbook()
    wb.worksheets[0].title = ABA
    wb.worksheets[0].cell(LINHA_CABECALHO, 1, DATA)
    wb.save(tmp)
    try:
        ler_linhas_pendentes(tmp)
        raise AssertionError("devia recusar planilha fora do modelo")
    except ValueError as e:
        assert "Pasta" in str(e)
    os.remove(tmp)
    print("retroativo.py OK")


if __name__ == "__main__":
    _demo()
