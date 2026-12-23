"""Processo legislativo da ALERJ (Lotus Domino).

O Domino (alerjln1) derruba URLs com '&' quando acessado direto, e a saída JSON/XML está
desligada. O caminho é o proxy oficial do site:
    http://www3.alerj.rj.gov.br/lotus_notes/default.asp?id=<n>&URL=<base64(caminho Domino)>
que devolve o HTML da view dentro de #divConteudo. Paginação: &Start=N&Count=100.

Views da legislatura 2023-2027 (scpro2327.nsf/Internet/...): uma linha por proposição com
código (AAAA + tipo + número), ementa, data de publicação e autores. A view vem do mais novo
para o mais antigo, então a coleta diária para quando encontra uma página só de códigos já vistos.
Limitação: mudança de tramitação em proposição antiga não aparece na view; o coletor de
detalhe recoleta documentos (capado por execução) para atualizar situação/regime.
"""
from __future__ import annotations

import base64
import json
import re

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import db
from ..nomes import Resolvedor
from .base import Coletor, Contexto

WWW3 = "http://www3.alerj.rj.gov.br/lotus_notes/default.asp"
DOMINO = "http://alerjln1.alerj.rj.gov.br"
BANCO = "scpro2327.nsf"   # legislatura 2023-2027; a de 2027-2031 terá outro nome (trocar aqui)

# tipo -> view. Moções (MocaoInt) ficam de fora por padrão: volume alto e quase todas honoríficas.
VIEWS = {
    "PL": "LeiInt", "PLC": "LeiCompInt", "PEC": "EmendaInt", "PR": "ResolucaoInt",
    "PDL": "DecretoInt", "INDLEG": "IndLegInt", "IND": "IndInt", "REQ": "ReqInt", "REQINF": "ReqInfInt",
}
POR_PAGINA = 100
PAGINAS_CARGA_INICIAL = 200   # teto de segurança por tipo (leis)


def www3(ctx: Contexto, caminho: str, id_menu: int = 161):
    url_b64 = base64.b64encode(caminho.encode()).decode()
    resp = ctx.http.get(WWW3, params={"id": id_menu, "URL": url_b64})
    return HTMLParser(resp.content.decode("utf-8", "replace"))


def _linhas_view(html: HTMLParser):
    raiz = html.css_first("#divConteudo") or html
    for tr in raiz.css("tr"):
        a = tr.css_first("a[data-role*='OpenDocument']")
        if not a:
            continue
        yield [td.text(strip=True) for td in tr.css("td")], a.attributes.get("data-role", "")


def _data_br(s: str | None) -> str | None:
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", s or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


def _ementa(s: str) -> str:
    # a coluna traz "EMENTA =>codigo => {comissões}"
    return s.split("=>")[0].strip()


class AlerjProposicoes(Coletor):
    nome = "alerj_proposicoes"
    descricao = "ALERJ: projetos, indicações e requerimentos (autoria e data)"
    depende_de = ("alerj_deputados", "tse")

    PAGINAS_HISTORICO_POR_EXECUCAO = 40

    def coletar(self, ctx: Contexto) -> int:
        """Duas passadas por tipo:
        1) incremental: do início da view até uma página inteira já conhecida;
        2) histórico: continua de onde parou na execução anterior (posição salva no cursor),
           no máximo PAGINAS_HISTORICO_POR_EXECUCAO páginas, até a view acabar."""
        res, agora, total = Resolvedor(ctx.con), db.agora(), 0
        estado = _estado(db.ler_cursor(ctx.con, self.nome))
        for tipo, view in VIEWS.items():
            conhecidos = {r[0] for r in ctx.con.execute("SELECT numero FROM proposicao WHERE tipo=?", (tipo,))}
            start = 1
            while True:  # passada incremental
                n, novos = self._pagina(ctx, tipo, view, start, conhecidos, res, agora)
                total += n
                start += POR_PAGINA
                if n == 0 or novos == 0 or (ctx.limite and total >= ctx.limite):
                    break
            hist = estado.get(tipo, {"start": start})
            if hist.get("fim"):
                continue
            pos = max(hist.get("start", start), start)
            for _ in range(self.PAGINAS_HISTORICO_POR_EXECUCAO):  # passada de histórico
                if ctx.limite and total >= ctx.limite:
                    break
                n, _novos = self._pagina(ctx, tipo, view, pos, conhecidos, res, agora)
                total += n
                if n == 0:
                    hist["fim"] = agora
                    break
                pos += POR_PAGINA
            hist["start"] = pos
            estado[tipo] = hist
            db.gravar_cursor(ctx.con, self.nome, json.dumps(estado))
            ctx.con.commit()
        db.gravar_cursor(ctx.con, self.nome, json.dumps(estado))
        ctx.con.commit()
        return total

    def _pagina(self, ctx, tipo, view, start, conhecidos, res, agora) -> tuple[int, int]:
        html = www3(ctx, f"/{BANCO}/Internet/{view}?OpenForm&Start={start}&Count={POR_PAGINA}")
        props, autores, novos = [], [], 0
        for cel, doc in _linhas_view(html):
            codigo = cel[0]
            if not re.fullmatch(r"\d{9,12}", codigo):
                continue
            novos += codigo not in conhecidos
            conhecidos.add(codigo)
            pid = f"{tipo}-{codigo}"
            props.append({
                "id": pid, "tipo": tipo, "numero": codigo, "ano": int(codigo[:4]),
                "ementa": _ementa(cel[2]) if len(cel) > 2 else None,
                "data_apresentacao": _data_br(cel[3]) if len(cel) > 3 else None,
                "url": f"{DOMINO}{doc}", "fonte": self.nome, "coletado_em": agora,
            })
            for i, (nome, dep) in enumerate(res.resolver_lista(cel[4] if len(cel) > 4 else "", self.nome)):
                autores.append({"proposicao_id": pid, "autor_nome": nome, "deputado_id": dep, "principal": int(i == 0)})
        db.upsert(ctx.con, "proposicao", props, ("id",))
        db.upsert(ctx.con, "proposicao_autor", autores, ("proposicao_id", "autor_nome"))
        ctx.con.commit()
        return len(props), novos


class AlerjProposicoesDetalhe(Coletor):
    """Abre o documento de cada proposição para regime, protocolo e tramitação.
    Capado por execução (MAX_DOCS) para não martelar o Domino: o backlog drena em alguns dias.
    Prioridade: nunca detalhadas (mais novas primeiro); depois as em tramitação mais antigas."""
    nome = "alerj_proposicoes_detalhe"
    descricao = "ALERJ: detalhe das proposições (regime, protocolo, tramitação)"
    depende_de = ("alerj_proposicoes",)
    MAX_DOCS = 400

    def coletar(self, ctx: Contexto) -> int:
        cap = min(self.MAX_DOCS, ctx.limite or self.MAX_DOCS)
        alvo = ctx.con.execute("""
            SELECT id, url FROM proposicao WHERE fonte='alerj_proposicoes' AND url IS NOT NULL
            AND tipo IN ('PL','PLC','PEC','PR','PDL','INDLEG')
            ORDER BY (atualizado_fonte IS NOT NULL), atualizado_fonte, data_apresentacao DESC LIMIT ?""", (cap,)).fetchall()
        agora, n = db.agora(), 0
        for r in alvo:
            caminho = r["url"].replace(DOMINO, "")
            html = www3(ctx, caminho)
            raiz = html.css_first("#divConteudo") or html
            texto = re.sub(r"\n\s*\n+", "\n", raiz.text(separator="\n"))
            info = _info_basica(texto)
            tram = _tramitacao(texto)
            ctx.con.execute(
                "UPDATE proposicao SET regime=COALESCE(?, regime), situacao=COALESCE(?, situacao), atualizado_fonte=? WHERE id=?",
                (info.get("Regime de Tramitação"), tram[-1]["descricao"][:300] if tram else None, agora, r["id"]),
            )
            db.upsert(ctx.con, "tramitacao", [{"proposicao_id": r["id"], **t} for t in tram], ("proposicao_id", "data", "seq"))
            n += 1
            if n % 50 == 0:
                ctx.con.commit()
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return n


def _estado(valor: str | None) -> dict:
    """Cursor em JSON {tipo: {start, fim}}; valores antigos (timestamp) viram estado vazio."""
    try:
        v = json.loads(valor or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _info_basica(texto: str) -> dict[str, str]:
    i = texto.find("Informações Básicas")
    if i < 0:
        return {}
    linhas = [l.strip() for l in texto[i:].split("\n")[1:40] if l.strip()]
    chaves = {"Código", "Autor", "Protocolo", "Mensagem", "Regime de Tramitação", "Link"}
    out, k = {}, None
    for l in linhas:
        if l in chaves:
            k = l
        elif k and k not in out:
            out[k] = l
    return out


def _tramitacao(texto: str) -> list[dict]:
    i = texto.upper().find("TRAMITAÇÃO\n")
    if i < 0:
        return []
    out = []
    for seq, m in enumerate(re.finditer(r"(\d{2}/\d{2}/\d{4})\s*\n?([^\n]{3,300})", texto[i:i + 20000])):
        out.append({"data": _data_br(m.group(1)), "seq": seq, "descricao": m.group(2).strip(), "orgao": None})
    return out


class AlerjLeis(Coletor):
    nome = "alerj_leis"
    descricao = "ALERJ: leis ordinárias e complementares estaduais (CONTLEI)"
    depende_de = ("alerj_deputados", "tse")
    VIEWS = {"LEI": "LeiOrdInt", "LC": "LeiCompInt"}

    ANO_MINIMO = 2023            # histórico: leis desta legislatura em diante
    PAGINAS_HISTORICO_POR_EXECUCAO = 20

    def coletar(self, ctx: Contexto) -> int:
        res, agora, total = Resolvedor(ctx.con), db.agora(), 0
        estado = _estado(db.ler_cursor(ctx.con, self.nome))
        for tipo, view in self.VIEWS.items():
            conhecidos = {r[0] for r in ctx.con.execute("SELECT id FROM norma WHERE tipo=?", (tipo,))}
            start = 1
            while True:  # incremental
                n, novos, ano_min = self._pagina(ctx, tipo, view, start, conhecidos, res, agora)
                total += n
                start += POR_PAGINA
                if n == 0 or novos == 0 or (ctx.limite and total >= ctx.limite):
                    break
            hist = estado.get(tipo, {"start": start})
            if not hist.get("fim"):
                pos = max(hist.get("start", start), start)
                for _ in range(self.PAGINAS_HISTORICO_POR_EXECUCAO):
                    if ctx.limite and total >= ctx.limite:
                        break
                    n, _novos, ano_min = self._pagina(ctx, tipo, view, pos, conhecidos, res, agora)
                    total += n
                    pos += POR_PAGINA
                    if n == 0 or (ano_min and ano_min < self.ANO_MINIMO):
                        hist["fim"] = agora
                        break
                hist["start"] = pos
                estado[tipo] = hist
            db.gravar_cursor(ctx.con, self.nome, json.dumps(estado))
            ctx.con.commit()
        return total

    def _pagina(self, ctx, tipo, view, start, conhecidos, res, agora):
        linhas = list(_linhas_view(www3(ctx, f"/contlei.nsf/{view}?OpenForm&Start={start}&Count={POR_PAGINA}", 144)))
        normas, novos = [], 0
        for cel, doc in linhas:
            if len(cel) < 6 or not cel[0].isdigit() or not cel[1].isdigit():
                continue
            nid = f"{tipo}-{cel[1]}-{cel[0]}"
            novos += nid not in conhecidos
            conhecidos.add(nid)
            url = f"{DOMINO}{doc}"
            normas.append({
                "id": nid, "tipo": tipo, "numero": cel[0], "ano": int(cel[1]), "data": None,
                "ementa": cel[4].strip(), "proposicao_id": None, "url": url, "fonte": self.nome, "coletado_em": agora,
            })
            # a autoria da lei fica em proposicao/proposicao_autor (id = id da norma)
            db.upsert(ctx.con, "proposicao", [{
                "id": nid, "tipo": tipo, "numero": cel[0], "ano": int(cel[1]), "ementa": cel[4].strip(),
                "situacao": cel[3] or None, "url": url, "fonte": self.nome, "coletado_em": agora,
            }], ("id",))
            db.upsert(ctx.con, "proposicao_autor", [
                {"proposicao_id": nid, "autor_nome": a, "deputado_id": dep, "principal": int(i == 0)}
                for i, (a, dep) in enumerate(res.resolver_lista(cel[5], self.nome))], ("proposicao_id", "autor_nome"))
        db.upsert(ctx.con, "norma", normas, ("id",))
        ctx.con.commit()
        return len(normas), novos, min((n["ano"] for n in normas), default=None)
