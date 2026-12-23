"""Plenário da ALERJ.

- Faltas mensais: http://alerjln1.alerj.rj.gov.br/ordemdia.nsf/presint?OpenForm lista um documento
  por mês (data no formato MM/DD/AAAA do Domino). Cada documento é uma tabela com duas colunas de
  deputados: NOME | FALTAS | DIAS. Publicado no mês seguinte. Não há presença por sessão.
- Pauta: http://www2.alerj.rj.gov.br/ordemdodia/pauta/?op=D&data=AAAA;MM;DD devolve o HTML da
  Ordem do Dia (itens numerados "1º)", tipo e número da proposição, autoria, ementa, pareceres).

Lacuna conhecida: a ALERJ não publica voto nominal por deputado (só o placar na nota taquigráfica).
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import config, db
from ..nomes import Resolvedor
from .base import Coletor, Contexto

DOMINO = "http://alerjln1.alerj.rj.gov.br"
PAUTA = "http://www2.alerj.rj.gov.br/ordemdodia/pauta/"
MESES = {m: i for i, m in enumerate(
    ["JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO",
     "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO"], start=1)}


def _texto(html: HTMLParser) -> str:
    for s in html.css("style, script"):
        s.decompose()
    return re.sub(r"\s*\n\s*", "\n", html.root.text(separator="\n"))


class AlerjFaltas(Coletor):
    nome = "alerj_faltas"
    intervalo_horas = 72
    descricao = "ALERJ: faltas mensais dos deputados nas sessões deliberativas"
    depende_de = ("alerj_deputados", "tse")

    def coletar(self, ctx: Contexto) -> int:
        res, agora, n = Resolvedor(ctx.con), db.agora(), 0
        lista = HTMLParser(ctx.http.get(f"{DOMINO}/ordemdia.nsf/presint?OpenForm").content.decode("latin-1"))
        vistos = {r[0] for r in ctx.con.execute("SELECT DISTINCT url FROM falta_mensal")}
        docs = [(a.attributes["href"], a.text(strip=True)) for a in lista.css("a[href*='OpenDocument']")]
        for href, publicado in docs[: (ctx.limite or 24)]:
            url = href if href.startswith("http") else f"{DOMINO}{href}"
            if url in vistos and not ctx.desde:
                continue
            html = HTMLParser(ctx.http.get(url).content.decode("latin-1"))
            texto = _texto(html)
            m_mes = re.search(r"M[êe]s de\s*:\s*\n?\s*([A-Za-zÇç]+)", texto)
            m_pub = re.match(r"(\d{2})/(\d{2})/(\d{4})", publicado)
            if not (m_mes and m_pub):
                continue
            mes = MESES.get(m_mes.group(1).upper().replace("Ç", "C"))
            ano_pub, mes_pub = int(m_pub.group(3)), int(m_pub.group(1))
            ano = ano_pub - 1 if mes and mes > mes_pub else ano_pub  # dezembro publicado em janeiro
            competencia = f"{ano}-{mes:02d}"
            linhas = []
            for tr in html.css("tr"):
                cel = [td.text(strip=True) for td in tr.css("td")]
                for i in range(0, len(cel) - 2, 3):
                    nome, faltas, dias = cel[i], cel[i + 1], cel[i + 2]
                    if not nome or nome.upper() == "DEPUTADO":
                        continue
                    linhas.append({
                        "competencia": competencia, "nome_fonte": nome,
                        "deputado_id": res.resolver(nome, self.nome),
                        "faltas": int(faltas) if faltas.isdigit() else 0, "dias": dias or None,
                        "publicado_em": f"{ano_pub}-{mes_pub:02d}-{m_pub.group(2)}", "url": url,
                        "fonte": self.nome, "coletado_em": agora,
                    })
            n += db.upsert(ctx.con, "falta_mensal", linhas, ("competencia", "nome_fonte"))
            ctx.con.commit()
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return n


ITEM = re.compile(r"\n(\d{1,3})º\)\n")
PROP = re.compile(r"(PROJETO DE [A-ZÇÃÕÉ ]+?|PROPOSTA DE EMENDA CONSTITUCIONAL|VETO [A-Z ]+?|INDICAÇÃO LEGISLATIVA|MOÇÃO|REQUERIMENTO)\s+N[º°o]\s*([\d.]+)/(\d{4})")
AUTORIA = re.compile(r"de autoria d[oa]s?\s+(.+?),\s*que", re.S)


class AlerjPauta(Coletor):
    nome = "alerj_pauta"
    descricao = "ALERJ: Ordem do Dia (pauta do plenário) por data"
    depende_de = ("alerj_deputados", "tse")

    def coletar(self, ctx: Contexto) -> int:
        res, agora, n = Resolvedor(ctx.con), db.agora(), 0
        ini, fim = self.janela(ctx)
        if not ctx.desde and not db.ler_cursor(ctx.con, self.nome):
            ini = fim - timedelta(days=90)  # carga inicial curta: pauta é útil para o recente
        dia = ini
        while dia <= fim + timedelta(days=7):  # a pauta da semana seguinte já costuma estar publicada
            if dia.weekday() < 5:
                n += self._dia(ctx, dia, res, agora)
            dia += timedelta(days=1)
        db.gravar_cursor(ctx.con, self.nome, fim.isoformat())
        ctx.con.commit()
        return n

    def _dia(self, ctx, dia: date, res: Resolvedor, agora: str) -> int:
        url = f"{PAUTA}?op=D&data={dia.year};{dia.month:02d};{dia.day:02d}"
        resp = ctx.http.get(PAUTA, params={"op": "D", "data": f"{dia.year};{dia.month:02d};{dia.day:02d}"}, arquivar=False)
        texto = _texto(HTMLParser(resp.content.decode("utf-8", "replace")))
        if "º)" not in texto:
            return 0
        if config.ARQUIVAR_BRUTO:
            ctx.http._arquivar(url, resp)  # só arquiva dias com pauta
        sessao = None
        m = re.search(r"\n(SESS[ÃA]O [A-ZÇÃÉ ]+)\n", texto)
        sessao = m.group(1).strip() if m else "SESSÃO"
        partes = ITEM.split(texto)
        linhas, fase_anterior = [], partes[0].strip().split("\n")[-1] if partes else None
        for i in range(1, len(partes) - 1, 2):
            ordem, corpo = int(partes[i]), partes[i + 1]
            prop = PROP.search(corpo)
            aut = AUTORIA.search(corpo)
            autoria = re.sub(r"\s+", " ", aut.group(1)).strip() if aut else None
            if autoria:
                autoria = re.sub(r"^(Deputad[oa]s?|Senhor[ae]s? Deputad[oa]s?)\s+", "", autoria)
            ementa = None
            if aut:
                resto = corpo[aut.end():]
                ementa = re.sub(r"\s+", " ", re.split(r"\nPARECERES|\nEM REGIME|\nEM VOTAÇÃO|\nREDAÇÃO FINAL|\nEM DISCUSSÃO", resto)[0]).strip()
            linhas_corpo = [l for l in corpo.strip().split("\n") if l.strip()]
            pareceres = corpo.split("PARECERES DAS COMISSÕES:")[1][:2000].strip() if "PARECERES DAS COMISSÕES:" in corpo else None
            primeiro_autor = re.split(r",| e ", autoria)[0].strip() if autoria else None
            linhas.append({
                "data": dia.isoformat(), "ordem": ordem, "sessao": sessao, "fase": fase_anterior,
                "tipo_prop": prop.group(1).strip() if prop else None,
                "numero": int(prop.group(2).replace(".", "")) if prop else None,
                "ano": int(prop.group(3)) if prop else None, "autoria": autoria,
                "deputado_id": res.resolver(primeiro_autor, self.nome) if primeiro_autor else None,
                "ementa": ementa, "pareceres": pareceres, "url": url, "fonte": self.nome, "coletado_em": agora,
            })
            # a fase ("REDAÇÃO FINAL", "EM VOTAÇÃO - ...") vem antes do número do item:
            # é a última linha do corpo anterior
            fases = [l for l in linhas_corpo[-3:] if re.match(r"(EM |REDAÇÃO|VETO|URGÊNCIA|DISCUSSÃO|VOTAÇÃO)", l)]
            fase_anterior = fases[-1] if fases else None
        return db.upsert(ctx.con, "pauta_item", linhas, ("data", "sessao", "ordem"))
