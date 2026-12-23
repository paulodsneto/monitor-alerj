"""Emendas impositivas estaduais (LC 219/2024, 221/2024, 232/2026), publicadas pela SEPLAG/Redeplan.

Página: https://www.redeplan.planejamento.rj.gov.br/demaisprocessos/emendas.html
Não há API: a página lista CSVs (sep ';', UTF-8 com BOM) cujo nome muda a cada publicação.
Três famílias de arquivo:
  - detalhamento (base_*): emenda, autor, valor, objeto, beneficiário, CNPJ, município, modalidade;
  - processos SEI: número do processo de cada emenda;
  - execução bimestral/quadrimestral: linha da emenda traz a dotação, linhas seguintes
    (código vazio, célula mesclada) trazem cada empenho com empenhado/liquidado/pago.
Incremental: o arquivo bruto é versionado por hash; reprocessar tudo é barato (~MB).
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from urllib.parse import urljoin, quote

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import db
from .base import Coletor, Contexto, so_digitos, valor_br

PAGINA = "https://www.redeplan.planejamento.rj.gov.br/demaisprocessos/emendas.html"


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", (h or "").replace("\ufeff", "")).strip().lower()


def _ano(href: str) -> int | None:
    m = re.search(r"/(20\d\d)/", href) or re.search(r"(20\d\d)(?!\d)", href.rsplit("/", 1)[-1])
    return int(m.group(1)) if m else None


def _data_arquivo(nome: str) -> str:
    """ddmmaaaa no nome -> aaaammdd (para ordenar versões); sem data, ordena por último."""
    m = re.search(r"(\d{2})(\d{2})(20\d\d)", nome)
    return f"{m.group(3)}{m.group(2)}{m.group(1)}" if m else "00000000"


def _periodo(nome: str) -> int:
    """Ordem do relatório de execução: 1º..6º bimestre / 1º..3º quadrimestre (valores acumulados)."""
    n = nome.lower()
    m = re.search(r"(\d)\s*[ºo°]?\s*[_ ]?(bi|quadri)", n) or re.search(r"(\d)[_ ](bimestre|quadri)", n)
    return int(m.group(1)) if m else 0


class EmendasRedeplan(Coletor):
    nome = "emendas_redeplan"
    intervalo_horas = 72
    descricao = "SEPLAG/Redeplan: empenhos (NE) de cada emenda impositiva e processo SEI"
    # A fonte primária da emenda é o CGPOF (diário, SIAFE-Rio). Daqui vem o que só a Redeplan tem:
    # o número de cada empenho (liga ao TCE-RJ e ao DOERJ) e o SEI quando o CGPOF não traz.
    depende_de = ("emendas_cgpof",)

    def _ler_csv(self, ctx: Contexto, href: str) -> list[list[str]]:
        url = urljoin(PAGINA, quote(href, safe="/:%._-"))
        raw = ctx.http.get(url).content
        for enc in ("utf-8-sig", "latin-1"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        return list(csv.reader(io.StringIO(txt), delimiter=";"))

    def coletar(self, ctx: Contexto) -> int:
        html = HTMLParser(ctx.http.get(PAGINA).text)
        links = []
        for a in html.css("a[href]"):
            href = a.attributes.get("href") or ""
            if href.lower().endswith(".csv") and href not in links:
                links.append(href)

        detalhe, sei, execucao = defaultdict(list), defaultdict(list), defaultdict(list)
        for h in links:
            nome = h.rsplit("/", 1)[-1].lower()
            ano = _ano(h)
            if not ano:
                continue
            if "processossei" in nome.replace(" ", ""):
                sei[ano].append(h)
            elif "execu" in nome:
                execucao[ano].append(h)
            elif "detalhamento" in nome or nome.startswith("base_"):
                detalhe[ano].append(h)

        agora = db.agora()
        total = 0
        for ano in sorted(detalhe):
            # a versão mais recente do detalhamento vence (upsert na ordem de data)
            for h in sorted(detalhe[ano], key=lambda x: _data_arquivo(x.rsplit("/", 1)[-1])):
                total += self._detalhamento(ctx, h, ano, agora)
        for ano in sorted(sei):
            for h in sei[ano]:
                self._sei(ctx, h)
        for ano in sorted(execucao):
            ultimo = max(execucao[ano], key=lambda x: _periodo(x.rsplit("/", 1)[-1]))
            total += self._execucao(ctx, ultimo, agora)
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return total

    def _detalhamento(self, ctx, href, ano, agora) -> int:
        linhas = self._ler_csv(ctx, href)
        cab = [_norm(c) for c in linhas[0]]
        idx = {c: i for i, c in enumerate(cab) if c}

        def g(row, *nomes):
            for n in nomes:
                i = idx.get(n)
                if i is not None and i < len(row):
                    return row[i].strip()
            return None

        out = []
        for row in linhas[1:]:
            ident = g(row, "identificador")
            if not ident or not ident.isdigit():
                continue
            out.append({
                "id": ident,
                "ano": ano,
                "autor_nome": g(row, "autor"),
                "tipo": "individual impositiva",
                "objeto": g(row, "objeto"),
                "beneficiario_doc": so_digitos(g(row, "cnpj")),
                "beneficiario_nome": g(row, "beneficiário", "beneficiario"),
                "municipio": g(row, "município", "municipio"),
                "orgao_executor": g(row, "uo"),
                "valor_previsto": valor_br(g(row, "valor")),
                "situacao": " | ".join(x for x in (g(row, "modalidade"), g(row, "categoria")) if x) or None,
                "fonte": self.nome,
                "url_origem": urljoin(PAGINA, href),
                "coletado_em": agora,
            })
            if ctx.limite and len(out) >= ctx.limite:
                break
        # completa o que faltar no CGPOF; não sobrescreve a fonte primária
        for o in out:
            ctx.con.execute(
                "UPDATE emenda SET beneficiario_doc=COALESCE(beneficiario_doc, ?), "
                "beneficiario_nome=COALESCE(beneficiario_nome, ?) WHERE id=?",
                (o["beneficiario_doc"], o["beneficiario_nome"], o["id"]),
            )
        return 0

    def _sei(self, ctx, href) -> None:
        linhas = self._ler_csv(ctx, href)
        cab = [_norm(c) for c in linhas[0]]
        try:
            i_id, i_sei = cab.index("identificador"), next(i for i, c in enumerate(cab) if "processo" in c)
        except (ValueError, StopIteration):
            return
        for row in linhas[1:]:
            if len(row) > i_sei and row[i_id].strip().isdigit() and row[i_sei].strip():
                ctx.con.execute("UPDATE emenda SET processo_sei=COALESCE(processo_sei, ?) WHERE id=?", (row[i_sei].strip(), row[i_id].strip()))

    def _execucao(self, ctx, href, agora) -> int:
        linhas = self._ler_csv(ctx, href)
        # cabeçalho real é a linha que contém "Cod. Emenda"
        h = next((i for i, r in enumerate(linhas) if any("cod. emenda" in _norm(c) for c in r)), None)
        if h is None:
            # relatórios antigos (2024) agregam por ação, sem código de emenda: nada a ligar
            return 0
        cab = [_norm(c) for c in linhas[h]]
        col = lambda nome: next(i for i, c in enumerate(cab) if c.startswith(nome))
        i_pos, i_cod, i_ne, i_desc = col("posição"), col("cod. emenda"), col("nº empenho"), col("descrição")
        i_emp, i_liq, i_pag = col("empenhado"), col("liquidado"), col("pago")

        atual, posicao = None, None
        empenhos = []
        for r in linhas[h + 1:]:
            if len(r) <= i_pag or "total" in r[i_pos].lower():
                continue
            if r[i_pos].strip():
                posicao = r[i_pos].strip()
            cod = r[i_cod].strip()
            if cod:
                atual = cod
                continue
            ne = r[i_ne].strip()
            if atual and ne and ne != "-":
                vals = [valor_br(r[i]) or 0.0 for i in (i_emp, i_liq, i_pag)]
                empenhos.append({
                    "emenda_id": atual, "empenho": ne, "descricao": r[i_desc].strip()[:2000],
                    "empenhado": vals[0], "liquidado": vals[1], "pago": vals[2],
                    "posicao": posicao, "fonte": self.nome, "coletado_em": agora,
                })
        db.upsert(ctx.con, "emenda_empenho", empenhos, ("emenda_id", "empenho"))
        return len(empenhos)
