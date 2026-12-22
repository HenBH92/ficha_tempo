"""Janela de prévia do lançamento retroativo: mostra as linhas lidas de uma ou mais
planilhas retroativas (ver retroativo.py) antes de mandar pro AdvWin, com campos
editáveis e possibilidade de excluir linhas do lote. Sem cronômetro - são horas já
registradas no passado, só falta lançar."""
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

import advwin
import favoritos
import planilha
import retroativo
from cores import (
    COR_AZUL, COR_BORDA_CARD, COR_FUNDO_CARD, COR_FUNDO_LINHA, COR_HOVER_NEUTRO,
    COR_PERIGO, COR_PERIGO_HOVER, COR_POPUP_TEXTO, COR_PRIMARIA, COR_PRIMARIA_CLARA,
    COR_PRIMARIA_HOVER, COR_RELOGIO_DIGITO, COR_RELOGIO_LEGENDA, COR_SUCESSO,
    COR_TEXTO_PRIMARIO, COR_TEXTO_SUAVE,
)
from widgets import BuscaCombobox, cabecalho


def selecionar_planilhas(parent) -> list[Path]:
    caminhos = filedialog.askopenfilenames(
        parent=parent, title="Selecionar planilha(s) retroativa(s)", filetypes=[("Planilha Excel", "*.xlsx")]
    )
    return [Path(caminho) for caminho in caminhos]


def _ler_planilhas(caminhos):
    resultado = []
    avisos = []
    for caminho in caminhos:
        try:
            linhas = retroativo.ler_linhas_pendentes(caminho)
        except Exception as e:
            avisos.append(f"{caminho.name}: não foi possível ler ({e})")
            continue
        if not linhas:
            avisos.append(f"{caminho.name}: nenhuma linha pendente")
            continue
        resultado.append((caminho, linhas))
    return resultado, avisos


def baixar_modelo(parent) -> None:
    destino = filedialog.asksaveasfilename(
        parent=parent, title="Salvar planilha modelo", defaultextension=".xlsx",
        initialfile="planilha_modelo_ficha_tempo.xlsx", filetypes=[("Planilha Excel", "*.xlsx")],
    )
    if not destino:
        return
    try:
        retroativo.gerar_modelo(Path(destino))
    except OSError as e:  # ex.: destino aberto no Excel
        messagebox.showerror("Planilha modelo", f"Não foi possível salvar a planilha modelo:\n{e}")


def _formatar_horas(total: timedelta) -> str:
    minutos = round(total.total_seconds() / 60)
    return f"{minutos // 60}:{minutos % 60:02d}"


@dataclass(slots=True)
class _LinhaPreview:
    caminho: Path
    item: retroativo.LinhaRetroativa
    indice: int
    incluir: bool = True
    lancada: bool = False
    status: str = ""

    def horas(self):
        return planilha.parse_horas_cobraveis(self.item.horas_texto) or timedelta()


# Nome, título, largura em pixels a 100%.
COLUNAS = (
    ("incluir", "Incluir", 68), ("data", "Data", 110), ("pasta", "Pasta", 165),
    ("favorita", "★", 42), ("descricao", "Descrição", 260), ("horas_texto", "Horas", 85),
    ("parte_representada", "Parte representada", 190), ("status", "Status", 165),
    ("origem", "Planilha • linha", 180),
)
EDITAVEIS = ("data", "pasta", "descricao", "horas_texto", "parte_representada")


class JanelaRetroativa(ctk.CTkToplevel):
    def __init__(self, master, caminhos: list[Path], pastas_favoritas: list[str], area_atual="Trabalhista"):
        super().__init__(master)
        self.title("Lançamento retroativo no AdvWin")
        self.geometry("1160x660")
        self.minsize(860, 500)
        self._processando = self._carregando = False
        self.pastas_favoritas = pastas_favoritas
        self.area_atual = area_atual
        self.linhas_preview: list[_LinhaPreview] = []
        self.arquivos: list[Path] = []
        self._horas = timedelta()
        self._editor = None
        self._job_preencher = None

        cabecalho(self, "Lançamento retroativo").pack(fill="x")
        painel = ctk.CTkFrame(self, fg_color=COR_FUNDO_CARD, border_color=COR_BORDA_CARD, border_width=1)
        topo = ctk.CTkFrame(painel, fg_color="transparent")
        topo.pack(fill="x", padx=12, pady=10)
        self._construir_relogio_total(topo).pack(side="right")
        self.label_titulo = ctk.CTkLabel(topo, text="", font=ctk.CTkFont(size=15, weight="bold"),
                                        text_color=COR_TEXTO_PRIMARIO)
        self.label_titulo.pack(anchor="w")
        self.var_selecionar_todas = ctk.BooleanVar(value=True)
        self.selecionar = ctk.CTkCheckBox(topo, text="Selecionar todas", variable=self.var_selecionar_todas,
                                          command=self._alternar_selecionar_todas)
        self.selecionar.pack(side="left", padx=(0, 16))
        ctk.CTkLabel(topo, text="Clique para editar  ·  Enter confirma  ·  Esc cancela",
                     text_color=COR_TEXTO_SUAVE).pack(side="left")
        self._construir_tabela(painel)
        self.detalhe = ctk.CTkLabel(painel, text="", anchor="w", justify="left", wraplength=760,
                                    text_color=COR_TEXTO_SUAVE)
        self.detalhe.pack(fill="x", padx=12, pady=4)

        barra = ctk.CTkFrame(self, fg_color="transparent")
        barra.pack(side="bottom", fill="x", padx=16, pady=(0, 12))
        painel.pack(fill="both", expand=True, padx=16, pady=12)
        self.btn_lancar = ctk.CTkButton(barra, text="Lançar todas no AdvWin", height=34,
                                        fg_color=COR_PRIMARIA, hover_color=COR_PRIMARIA_HOVER,
                                        command=self._confirmar_lote)
        self.btn_lancar.pack(side="right")

        def secundario(texto, acao):
            botao = ctk.CTkButton(barra, text=texto, height=34, width=108, fg_color="transparent",
                                  border_width=1, border_color=COR_BORDA_CARD, text_color=COR_TEXTO_PRIMARIO,
                                  hover_color=COR_HOVER_NEUTRO, command=acao)
            botao.pack(side="right", padx=(0, 8))
            return botao

        self.btn_fechar = secundario("Fechar", self._fechar)
        self.btn_adicionar = secundario("Adicionar planilha(s)", self._adicionar_mais)
        self.btn_limpar = secundario("Limpar lista", self._limpar_lista)
        self.label_resumo = ctk.CTkLabel(barra, text="", anchor="w", justify="left",
                                         wraplength=270, text_color=COR_TEXTO_SUAVE)
        self.label_resumo.pack(side="left", fill="x", expand=True)
        self.protocol("WM_DELETE_WINDOW", self._fechar)
        self.transient(master)
        self.lift()
        self.focus_force()
        self._carregar(caminhos)

    def _construir_tabela(self, painel):
        caixa = ctk.CTkFrame(painel, fg_color="transparent")
        caixa.pack(fill="both", expand=True, padx=12)
        caixa.grid_rowconfigure(0, weight=1)
        caixa.grid_columnconfigure(0, weight=1)
        self.tabela = t = ttk.Treeview(
            caixa, columns=[c[0] for c in COLUNAS], show="headings",
            selectmode="browse", style="VLF.Treeview", height=5,
        )
        t.grid(row=0, column=0, sticky="nsew")
        y = ttk.Scrollbar(caixa, orient="vertical", command=t.yview)
        x = ttk.Scrollbar(caixa, orient="horizontal", command=t.xview)
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")
        t.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        for barra in (x, y):
            barra.bind("<ButtonPress-1>", self._encerrar_edicao)
        t.bind("<MouseWheel>", self._encerrar_edicao)
        t.bind("<Configure>", self._encerrar_edicao)
        t.bind("<Button-1>", self._clicar)
        t.bind("<<TreeviewSelect>>", self._mostrar_detalhe)
        t.bind("<space>", lambda e: self._acionar(t.focus(), "incluir"))
        t.bind("<Return>", lambda e: self._acionar(t.focus(), "data"))
        t.bind("<F2>", lambda e: self._acionar(t.focus(), "data"))
        t.bind("<Control-f>", lambda e: self._acionar(t.focus(), "favorita"))
        escala = ctk.ScalingTracker.get_widget_scaling(self)
        for nome, titulo, largura in COLUNAS:
            t.heading(nome, text=titulo)
            centro = nome in ("incluir", "data", "favorita", "horas_texto")
            t.column(nome, width=round(largura * escala), stretch=nome == "descricao",
                     minwidth=round(min(largura, 110) * escala), anchor="center" if centro else "w")
        self.estilizar_tabela()

    def estilizar_tabela(self):
        self._encerrar_edicao()
        escuro = ctk.get_appearance_mode() == "Dark"
        estilo = ttk.Style(self)
        if estilo.theme_use() != "clam":
            estilo.theme_use("clam")
        escala = ctk.ScalingTracker.get_widget_scaling(self)
        estilo.configure("VLF.Treeview", rowheight=round(34 * escala), font=("Segoe UI", 12),
                         borderwidth=0, foreground=COR_POPUP_TEXTO[escuro],
                         background=COR_FUNDO_CARD[escuro], fieldbackground=COR_FUNDO_CARD[escuro])
        estilo.configure("VLF.Treeview.Heading", font=("Segoe UI", 11, "bold"), padding=(6, 5),
                         background=COR_PRIMARIA_CLARA[escuro], foreground="white" if escuro else COR_AZUL)
        estilo.map("VLF.Treeview.Heading", background=[("active", COR_HOVER_NEUTRO[escuro])])
        estilo.map("VLF.Treeview", background=[("selected", COR_AZUL)], foreground=[("selected", "white")])
        self.tabela.tag_configure("impar", background=COR_FUNDO_LINHA[escuro])
        self.tabela.tag_configure("sucesso", foreground="#86dfa7" if escuro else COR_SUCESSO)
        self.tabela.tag_configure("erro", foreground="#ff998e" if escuro else COR_PERIGO)

    def _mostrar_detalhe(self, event=None):
        iid = self.tabela.focus()
        if iid:
            lp = self.linhas_preview[int(iid)]
            self.detalhe.configure(text=f"{lp.caminho.name} • Linha {lp.item.linha}   {lp.status}")
        else:
            self.detalhe.configure(text="")

    def _construir_relogio_total(self, master) -> ctk.CTkFrame:
        """Total de horas marcadas, estilizado como o relógio digital da tela principal."""
        caixa = ctk.CTkFrame(master, fg_color=COR_PRIMARIA, corner_radius=10,
                              border_width=1, border_color=COR_PRIMARIA_HOVER)
        conteudo = ctk.CTkFrame(caixa, fg_color="transparent")
        conteudo.pack(padx=20, pady=8)
        ctk.CTkLabel(conteudo, text="H O R A S   M A R C A D A S", font=ctk.CTkFont(size=10, weight="bold"),
                     text_color=COR_RELOGIO_LEGENDA).pack()
        self.label_total_horas = ctk.CTkLabel(
            conteudo, text="0:00", font=ctk.CTkFont(family="Consolas", size=30, weight="bold"),
            text_color=COR_RELOGIO_DIGITO,
        )
        self.label_total_horas.pack()
        return caixa

    def _atualizar_titulo(self) -> None:
        self.label_titulo.configure(
            text=f"{len(self.linhas_preview)} linha(s) de {len(self.arquivos)} planilha(s) "
                 "- revise e edite antes de lançar"
        )

    def _carregar(self, caminhos):
        self._carregando = True
        self.label_resumo.configure(text="Lendo planilha(s)…")
        self._bloquear_controles(True)
        self.btn_lancar.configure(state="disabled")
        self._atualizar_titulo()

        def ler():
            lotes, avisos = _ler_planilhas(caminhos)
            self.master.agendar_ui(lambda: self._receber(lotes, avisos))

        threading.Thread(target=ler, daemon=True).start()

    def _receber(self, lotes, avisos):
        if not self.winfo_exists():
            return
        if avisos:
            messagebox.showwarning("Lançamento retroativo", "\n".join(avisos), parent=self)
        if not lotes and not self.linhas_preview:
            self.destroy()
            return
        self.arquivos.extend(caminho for caminho, _ in lotes)
        linhas = ((caminho, item) for caminho, itens in lotes for item in itens)
        restantes = sum(len(itens) for _, itens in lotes)
        favoritas = set(self.pastas_favoritas)

        def preencher():
            nonlocal restantes
            self._job_preencher = None
            for _ in range(min(restantes, 200)):
                caminho, item = next(linhas)
                lp = _LinhaPreview(caminho, item, len(self.linhas_preview))
                self.linhas_preview.append(lp)
                self._horas += lp.horas()
                self.tabela.insert("", "end", iid=str(lp.indice), tags=("impar",) if lp.indice % 2 else (),
                                   values=("☑", item.data, item.pasta, "★" if item.pasta in favoritas else "☆",
                                           item.descricao, item.horas_texto, self._parte(item), "",
                                           f"{caminho.name} • {item.linha}"))
                restantes -= 1
            self._atualizar_titulo()
            self._mostrar_total()
            if restantes:
                self.label_resumo.configure(text=f"Carregando… faltam {restantes} linhas")
                self._job_preencher = self.after(1, preencher)
                return
            self._carregando = False
            self._bloquear_controles(False)
            self.label_resumo.configure(text="")
            if lotes:
                self.btn_lancar.configure(text="Lançar todas no AdvWin")
            self.btn_lancar.configure(state="normal" if any(not lp.lancada for lp in self.linhas_preview) else "disabled")
            self.var_selecionar_todas.set(all(lp.incluir or lp.lancada for lp in self.linhas_preview))

        preencher()

    def _bloquear_controles(self, bloquear):
        for botao in (self.btn_adicionar, self.btn_limpar, self.selecionar):
            botao.configure(state="disabled" if bloquear else "normal")

    @staticmethod
    def _parte(item):
        if advwin.exige_parte_representada(item.pasta):
            return item.parte_representada or "Selecione"
        return ""

    def _clicar(self, evento):
        self._encerrar_edicao()
        t = self.tabela
        if t.identify_region(evento.x, evento.y) == "cell":
            coluna = int(t.identify_column(evento.x)[1:]) - 1
            return self._acionar(t.identify_row(evento.y), COLUNAS[coluna][0])

    def _acionar(self, iid, coluna):
        if not iid:
            return "break"
        t = self.tabela
        t.focus_set()
        t.selection_set(iid)
        t.focus(iid)
        lp = self.linhas_preview[int(iid)]
        if self._carregando or self._processando or lp.lancada:
            return "break"
        if coluna == "incluir":
            self._incluir(lp, not lp.incluir)
            self._mostrar_total()
            if not lp.incluir:
                self.var_selecionar_todas.set(False)
        elif coluna == "favorita" and lp.item.pasta:
            pasta = lp.item.pasta
            self.pastas_favoritas[:] = favoritos.alternar_pasta(pasta)
            estrela = "★" if pasta in self.pastas_favoritas else "☆"
            for outra in self.linhas_preview:
                if outra.item.pasta == pasta:
                    t.set(str(outra.indice), "favorita", estrela)
        elif coluna in EDITAVEIS and (coluna != "parte_representada" or self._parte(lp.item)):
            self._editar(lp, coluna)
        return "break"

    def _editar(self, lp, coluna):
        t = self.tabela
        iid = str(lp.indice)
        t.see(iid)
        caixa = t.bbox(iid, coluna)
        if not caixa:
            return
        x, y, largura, altura = caixa
        if x < 0 or x + largura > t.winfo_width():
            total = sum(t.column(nome, "width") for nome, _, _ in COLUNAS)
            t.xview_moveto(t.xview()[0] + (x if x < 0 else x + largura - t.winfo_width() + 3) / total)
            x, y, largura, altura = t.bbox(iid, coluna)
        # bbox usa pixels físicos. O frame Tk evita aplicar a escala de DPI uma segunda vez.
        suporte = tk.Frame(t)
        suporte.place(x=x, y=y, width=largura, height=altura)
        if coluna in ("pasta", "parte_representada"):
            pasta = coluna == "pasta"
            combo = BuscaCombobox(suporte, self.pastas_favoritas if pasta else advwin.PARTES_REPRESENTADAS,
                                  estrito=not pasta, width=80, command=self._encerrar_edicao)
            combo.pack(fill="both", expand=True)
            combo.set(getattr(lp.item, coluna))
            campo = combo.entry
            combo._mostrar_todos()
        else:
            campo = ctk.CTkEntry(suporte, width=60, font=ctk.CTkFont(size=15))
            campo.pack(fill="both", expand=True)
            campo.insert(0, getattr(lp.item, coluna))
            campo.bind("<FocusOut>", self._encerrar_edicao)
            campo.bind("<Return>", self._encerrar_edicao)
        self._editor = (lp, coluna, suporte, campo)
        campo.bind("<Escape>", lambda e: self._encerrar_edicao(cancelar=True))
        campo.bind("<Tab>", lambda e: self._avancar_edicao(1))
        campo.bind("<Shift-Tab>", lambda e: self._avancar_edicao(-1))
        campo.focus_set()
        campo.select_range(0, "end")

    def _avancar_edicao(self, passo):
        lp, coluna, _, _ = self._editor
        self._encerrar_edicao()
        indice = EDITAVEIS.index(coluna) + passo
        if 0 <= indice < len(EDITAVEIS):
            self._acionar(str(lp.indice), EDITAVEIS[indice])
        return "break"

    def _encerrar_edicao(self, event=None, cancelar=False):
        if self._editor is None:
            return
        lp, coluna, suporte, campo = self._editor
        self._editor = None
        valor = campo.get().strip()
        suporte.destroy()
        if event is None or event.keysym in ("Return", "Escape"):
            self.tabela.focus_set()
        if cancelar:
            return "break"
        item = lp.item
        iid = str(lp.indice)
        if coluna == "parte_representada" and valor not in advwin.PARTES_REPRESENTADAS:
            valor = ""
        if coluna == "horas_texto" and lp.incluir:
            self._horas -= lp.horas()
        setattr(item, coluna, valor)
        if coluna == "horas_texto" and lp.incluir:
            self._horas += lp.horas()
            self._mostrar_total()
        if coluna == "pasta":
            self.tabela.set(iid, "favorita", "★" if valor in self.pastas_favoritas else "☆")
            if not advwin.exige_parte_representada(valor):
                item.parte_representada = ""
            self.tabela.set(iid, "parte_representada", self._parte(item))
        self.tabela.set(iid, coluna, self._parte(item) if coluna == "parte_representada" else valor)

    def _limpar_lista(self):
        if self._processando or self._carregando:
            return
        self._encerrar_edicao()
        if self.linhas_preview and not messagebox.askyesno(
            "Lançamento retroativo", "Isso vai remover todas as linhas carregadas da lista. Continuar?", parent=self
        ):
            return
        self.tabela.delete(*self.tabela.get_children())
        self.linhas_preview.clear()
        self.arquivos.clear()
        self._horas = timedelta()
        self._atualizar_titulo()
        self._mostrar_total()
        self.detalhe.configure(text="")
        self.label_resumo.configure(text="")
        self.btn_lancar.configure(text="Lançar todas no AdvWin", state="disabled")

    def _incluir(self, lp, valor):
        if lp.incluir != valor:
            self._horas += lp.horas() if valor else -lp.horas()
            lp.incluir = valor
            self.tabela.set(str(lp.indice), "incluir", "☑" if valor else "☐")

    def _alternar_selecionar_todas(self):
        self._encerrar_edicao()
        valor = self.var_selecionar_todas.get()
        for lp in self.linhas_preview:
            if not lp.lancada:
                self._incluir(lp, valor)
        self._mostrar_total()

    def _mostrar_total(self):
        self.label_total_horas.configure(text=_formatar_horas(self._horas))

    def _adicionar_mais(self):
        self._encerrar_edicao()
        caminhos = selecionar_planilhas(self)
        if caminhos:
            self._carregar(caminhos)

    def _fechar(self) -> None:
        if self._processando:
            messagebox.showwarning("Lançamento retroativo", "Aguarde o lote terminar antes de fechar esta janela.")
            return
        if self._job_preencher is not None:
            self.after_cancel(self._job_preencher)
        self.destroy()

    def _confirmar_lote(self) -> None:
        self._encerrar_edicao()
        if self._processando or self._carregando:
            return
        incluidas = [lp for lp in self.linhas_preview if lp.incluir and not lp.lancada]
        if not incluidas:
            messagebox.showinfo("Lançamento retroativo", "Nenhuma linha marcada para lançar.")
            return
        sem_parte = [f"Linha {lp.item.linha} ({lp.caminho.name})" for lp in incluidas
                     if advwin.exige_parte_representada(lp.item.pasta)
                     and lp.item.parte_representada not in advwin.PARTES_REPRESENTADAS]
        if sem_parte:
            self._avisar(messagebox.showwarning, "Parte representada obrigatória",
                         "Selecione a Parte representada antes de lançar:\n" + "\n".join(sem_parte))
            return
        if not messagebox.askyesno(
            "Lançar retroativo",
            f"Isso vai lançar {len(incluidas)} linha(s) no AdvWin, uma de cada vez. "
            "Essa ação não pode ser desfeita. Continuar?",
            icon="warning",
        ):
            return

        self._processando = True
        self._lote_atual = incluidas
        self._total = len(incluidas)
        self._ok = 0
        self._erros = 0
        self._cancelados = 0
        self._cancelar = cancelar = threading.Event()
        self._bloquear_controles(True)
        self.btn_lancar.configure(text="Abortar lançamento", fg_color=COR_PERIGO, hover_color=COR_PERIGO_HOVER,
                                  command=self._abortar_lote)
        for lp in incluidas:
            self._marcar_status(lp, "Na fila…")
            item = lp.item
            advwin.enfileirar(
                lambda item=item: advwin.lancar_horas(
                    advwin.pagina_advwin(), item.pasta, item.data, item.descricao, item.horas_texto,
                    self.area_atual, cobravel=False, parte_representada=item.parte_representada,
                    cancelado=cancelar.is_set,
                ),
                lambda resultado, erro, lp=lp, item=item: self._apos_linha(lp, item, erro),
            )

    def _abortar_lote(self) -> None:
        """As linhas que ainda não chegaram ao "Salvar" no AdvWin voltam sem lançar; a que já
        salvou (se houver) segue normal e aparece como lançada."""
        self._cancelar.set()
        self.btn_lancar.configure(text="Abortando...", state="disabled")

    def _apos_linha(self, lp: _LinhaPreview, item: retroativo.LinhaRetroativa, erro: Exception | None) -> None:
        """Grava o resultado na fila do AdvWin e entrega apenas os dados ao Tk."""
        marcado = False
        if erro is None:
            marcado = self._marcar_linha_segura(
                lp.caminho, item, f"Lançado em {datetime.now().strftime('%d/%m/%Y %H:%M')}"
            )
            try:
                horas = planilha.parse_horas_cobraveis(item.horas_texto) or timedelta()
                planilha.inserir_linha({
                    "data": datetime.strptime(item.data, "%d/%m/%Y").date(),
                    "cliente": item.cliente, "pasta": item.pasta,
                    "descricao": item.descricao, "horas": horas, "horas_cobraveis": timedelta(),
                }, planilha.CAMINHO_LOG_ADVWIN)
            except Exception:
                pass  # falha só no log local não deve travar o lote nem contar como erro
            status = "✓ lançado" if marcado else (
                "⚠ LANÇADO NO ADVWIN, mas não marcado na planilha (feche o arquivo e "
                "avise antes de reabrir esta planilha - senão duplica)"
            )
        elif isinstance(erro, advwin.Cancelado):
            status = "⊘ abortado - não lançado"
        else:
            mensagem = advwin.mensagem_amigavel(erro)
            self._marcar_linha_segura(lp.caminho, item, f"Erro: {mensagem}")
            status = f"✗ {mensagem}"
        self.master.agendar_ui(lambda: self._resultado_linha(lp, erro, status, marcado))

    def _marcar_status(self, lp, texto, tag=""):
        lp.status = texto
        iid = str(lp.indice)
        tags = ("impar",) if lp.indice % 2 else ()
        self.tabela.item(iid, tags=tags + ((tag,) if tag else ()))
        self.tabela.set(iid, "status", texto)
        if self.tabela.focus() == iid:
            self._mostrar_detalhe()

    def _resultado_linha(self, lp, erro, status, marcado):
        if erro is None:
            self._ok += 1
            lp.lancada = True
            self._incluir(lp, False)
            self._marcar_status(lp, status, "sucesso" if marcado else "erro")
        elif isinstance(erro, advwin.Cancelado):
            self._cancelados += 1
            self._marcar_status(lp, status)
        else:
            self._erros += 1
            self._marcar_status(lp, status, "erro")
        self.master._atualizar_botao_advwin()
        concluidos = self._ok + self._erros + self._cancelados
        self._atualizar_resumo(concluidos)
        if concluidos == self._total:
            self._finalizar_lote()

    def _marcar_linha_segura(self, caminho: Path, item: retroativo.LinhaRetroativa, texto_status: str) -> bool:
        try:
            retroativo.marcar_linha(caminho, item.linha, texto_status)
            return True
        except Exception as e:
            print(f"[retroativo] não deu pra marcar a linha {item.linha} em {caminho}: {e!r}")
            return False

    def _atualizar_resumo(self, concluidos: int) -> None:
        self.label_resumo.configure(text=f"Lançando... {concluidos}/{self._total} ({self._erros} com erro)")
        self._mostrar_total()

    def _finalizar_lote(self) -> None:
        self._processando = False
        abortados = f", {self._cancelados} abortada(s)" if self._cancelados else ""
        self.label_resumo.configure(text=f"Concluído: {self._ok} ok, {self._erros} com erro{abortados}.")
        self._bloquear_controles(False)
        self.btn_lancar.configure(fg_color=COR_PRIMARIA, hover_color=COR_PRIMARIA_HOVER, command=self._confirmar_lote)
        restantes = self._erros + self._cancelados
        if restantes:
            self.btn_lancar.configure(text=f"Tentar novamente ({restantes})", state="normal")
        elif any(not lp.lancada for lp in self.linhas_preview):
            self.btn_lancar.configure(text="Lançar todas no AdvWin", state="normal")
        else:
            self.btn_lancar.configure(text="Lote concluído", state="disabled")

        log = "\n".join(
            f"Linha {lp.item.linha} ({lp.caminho.name}) - {lp.item.pasta.strip()}: {lp.status}"
            for lp in self._lote_atual
        )
        if self._cancelados:
            self._avisar(messagebox.showinfo,
                "Lançamento abortado",
                f"{self._ok} lançada(s), {self._erros} com erro, {self._cancelados} abortada(s) sem lançar. "
                f"Corrija as linhas e lance de novo.\n\n{log}",
            )
        elif self._erros:  # mesmo alerta de erro do lançamento normal do card
            self._avisar(messagebox.showerror,
                "AdvWin",
                f"Não foi possível lançar no AdvWin {self._erros} de {self._total} linha(s) "
                f"({self._ok} lançada(s) com sucesso).\n\n{log}",
            )
        else:
            self._avisar(messagebox.showinfo,
                "Lançamento retroativo concluído",
                f"{self._ok} lançada(s) com sucesso.\n\n{log}",
            )

    def _avisar(self, mostrar, titulo, texto):
        # A caixa de mensagem do Windows não oferece rolagem para lotes extensos.
        if texto.count("\n") < 14 and len(texto) < 1400:
            mostrar(titulo, texto, parent=self)
            return
        janela = ctk.CTkToplevel(self)
        janela.title(titulo)
        janela.geometry("720x440")
        janela.transient(self)
        ctk.CTkButton(janela, text="Fechar", fg_color=COR_PRIMARIA, hover_color=COR_PRIMARIA_HOVER,
                      command=janela.destroy).pack(side="bottom", anchor="e", padx=16, pady=(0, 12))
        detalhes = ctk.CTkTextbox(janela, wrap="word")
        detalhes.pack(fill="both", expand=True, padx=16, pady=12)
        detalhes.insert("1.0", texto)
        detalhes.configure(state="disabled")
        janela.bind("<Escape>", lambda evento: janela.destroy())
        janela.grab_set()
        janela.focus_force()
