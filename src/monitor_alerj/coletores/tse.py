"""TSE dados abertos: candidaturas, bens e prestação de contas (RJ).

Zips no CDN (https://cdn.tse.jus.br/estatistica/sead/odsele/...), um CSV por UF (latin-1, ';').
Só o CSV do RJ é lido, por HTTP Range (zip_remoto). Incremental por ETag: se o zip não mudou
desde a última coleta, nada é baixado.

Escopo: candidaturas a deputado estadual no RJ eleitas ou suplentes, mais qualquer candidatura
de um deputado em exercício a outro cargo (ex.: deputado estadual que concorreu a federal).

LGPD: o TSE publica o CPF completo do candidato e de doadores pessoa física. Aqui o CPF do
candidato vira hash e o do doador PF vira a máscara da Receita (***nnnnnn**), a mesma usada no
quadro societário: permite cruzar doador x sócio (máscara + nome) sem guardar o CPF.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json

from .. import db
from ..nomes import Resolvedor, normalizar
from ..zip_remoto import abrir_membro, etag
from .base import Coletor, Contexto, so_digitos, valor_br

CDN = "https://cdn.tse.jus.br/estatistica/sead/odsele"
ANOS = (2022, 2026)
ELEITO_OU_SUPLENTE = ("ELEITO", "SUPLENTE", "MÉDIA", "QP")


def mascarar_doc(doc: str | None) -> str | None:
    d = so_digitos(doc)
    if not d:
        return None
    if len(d) == 11:  # CPF -> padrão da Receita no QSA
        return f"***{d[3:9]}**"
    return d.zfill(14) if len(d) <= 14 else d


def _csv(stream):
    return csv.DictReader(io.TextIOWrapper(stream, encoding="latin-1", newline=""), delimiter=";")


def _g(r, *nomes):
    for n in nomes:
        v = r.get(n)
        if v not in (None, "", "#NULO#", "#NULO", "-1"):
            return v.strip()
    return None


class Tse(Coletor):
    nome = "tse"
    intervalo_horas = 72
    descricao = "TSE: candidaturas e bens (2022 e 2026), deputados estaduais RJ"
    depende_de = ("alerj_deputados",)

    def coletar(self, ctx: Contexto) -> int:
        etags = json.loads(db.ler_cursor(ctx.con, self.nome) or "{}") if not ctx.desde else {}
        res = Resolvedor(ctx.con)
        agora, n = db.agora(), 0
        for ano in ANOS:
            url = f"{CDN}/consulta_cand/consulta_cand_{ano}.zip"
            tag = etag(url, ctx.http.client)
            if etags.get(url) != tag:
                n += self._candidatos(ctx, url, ano, res, agora)
                etags[url] = tag
                ctx.con.commit()
            url = f"{CDN}/bem_candidato/bem_candidato_{ano}.zip"
            tag = etag(url, ctx.http.client)
            if etags.get(url) != tag:
                n += self._bens(ctx, url, ano)
                etags[url] = tag
                ctx.con.commit()
        self._vincular_deputados(ctx)
        db.gravar_cursor(ctx.con, self.nome, json.dumps(etags))
        ctx.con.commit()
        return n

    def _candidatos(self, ctx, url, ano, res: Resolvedor, agora) -> int:
        _, stream, _ = abrir_membro(url, lambda m: m.endswith(f"_{ano}_RJ.csv"), ctx.http.client)
        linhas = []
        for r in _csv(stream):
            cargo = (_g(r, "DS_CARGO") or "").upper()
            sit = (_g(r, "DS_SIT_TOT_TURNO") or "").upper()
            dep_id = res.idx.get(normalizar(_g(r, "NM_URNA_CANDIDATO"))) or res.idx.get(normalizar(_g(r, "NM_CANDIDATO")))
            relevante = (cargo == "DEPUTADO ESTADUAL" and any(k in sit for k in ELEITO_OU_SUPLENTE)) or dep_id
            if not relevante:
                continue
            cpf = so_digitos(_g(r, "NR_CPF_CANDIDATO"))
            linhas.append({
                "sq_candidato": _g(r, "SQ_CANDIDATO"), "ano_eleicao": ano,
                "nome": _g(r, "NM_CANDIDATO"), "nome_urna": _g(r, "NM_URNA_CANDIDATO"),
                "numero": _g(r, "NR_CANDIDATO"), "partido": _g(r, "SG_PARTIDO"),
                "situacao_turno": f"{cargo}: {sit}" if cargo != "DEPUTADO ESTADUAL" else sit,
                "cpf_hash": hashlib.sha256(cpf.encode()).hexdigest() if cpf else None,
                "deputado_id": dep_id, "fonte": self.nome, "coletado_em": agora,
            })
        # o CSV traz uma linha por turno: a última vence
        return db.upsert(ctx.con, "candidato", list({l["sq_candidato"]: l for l in linhas}.values()), ("sq_candidato",))

    def _bens(self, ctx, url, ano) -> int:
        sqs = {r[0] for r in ctx.con.execute("SELECT sq_candidato FROM candidato WHERE ano_eleicao=?", (ano,))}
        _, stream, _ = abrir_membro(url, lambda m: m.endswith(f"_{ano}_RJ.csv"), ctx.http.client)
        linhas = []
        for r in _csv(stream):
            sq = _g(r, "SQ_CANDIDATO")
            if sq not in sqs:
                continue
            linhas.append({
                "sq_candidato": sq, "ordem": int(_g(r, "NR_ORDEM_BEM_CANDIDATO", "NR_ORDEM_CANDIDATO") or len(linhas)),
                "tipo": _g(r, "DS_TIPO_BEM_CANDIDATO"), "descricao": _g(r, "DS_BEM_CANDIDATO"),
                "valor": valor_br(_g(r, "VR_BEM_CANDIDATO")),
            })
        return db.upsert(ctx.con, "candidato_bem", linhas, ("sq_candidato", "ordem"))

    def _vincular_deputados(self, ctx) -> None:
        """Deputado em exercício herda o SQ da candidatura de 2022 que o elegeu (ou tornou suplente)."""
        ctx.con.execute("""
            UPDATE deputado SET tse_sq_candidato = (
                SELECT c.sq_candidato FROM candidato c
                WHERE c.deputado_id = deputado.id AND c.ano_eleicao = 2022 LIMIT 1)
            WHERE tse_sq_candidato IS NULL""")


class TseContas(Coletor):
    """Prestação de contas: zip de ~400 MB; lê só receitas e despesas contratadas do RJ por Range
    (~20 MB + ~120 MB). Só roda de novo quando o ETag do zip muda."""
    nome = "tse_contas"
    intervalo_horas = 168
    descricao = "TSE: receitas (doadores) e despesas (fornecedores) de campanha dos deputados"
    depende_de = ("tse",)

    def coletar(self, ctx: Contexto) -> int:
        etags = json.loads(db.ler_cursor(ctx.con, self.nome) or "{}") if not ctx.desde else {}
        agora, n = db.agora(), 0
        for ano in ANOS:
            url = f"{CDN}/prestacao_contas/prestacao_de_contas_eleitorais_candidatos_{ano}.zip"
            tag = etag(url, ctx.http.client)
            if etags.get(url) == tag:
                continue
            alvo = {r["sq_candidato"]: r["deputado_id"] for r in ctx.con.execute(
                "SELECT sq_candidato, deputado_id FROM candidato WHERE ano_eleicao=?", (ano,))}
            n += self._receitas(ctx, url, ano, alvo, agora)
            n += self._despesas(ctx, url, ano, alvo, agora)
            etags[url] = tag
            db.gravar_cursor(ctx.con, self.nome, json.dumps(etags))
            ctx.con.commit()
        return n

    def _receitas(self, ctx, url, ano, alvo, agora) -> int:
        _, stream, _ = abrir_membro(url, lambda m: m == f"receitas_candidatos_{ano}_RJ.csv", ctx.http.client)
        lote, n = [], 0
        for r in _csv(stream):
            sq = _g(r, "SQ_CANDIDATO")
            if sq not in alvo:
                continue
            lote.append({
                "id": f"{ano}-" + (_g(r, "SQ_RECEITA") or self.id_hash(sq, r.get("NR_CPF_CNPJ_DOADOR"), r.get("DT_RECEITA"), r.get("VR_RECEITA"))),
                "ano_eleicao": ano, "tse_sq_candidato": sq, "deputado_id": alvo[sq],
                "doador_doc": mascarar_doc(_g(r, "NR_CPF_CNPJ_DOADOR")),
                "doador_nome": _g(r, "NM_DOADOR_RFB", "NM_DOADOR"),
                "valor": valor_br(_g(r, "VR_RECEITA")), "data": _g(r, "DT_RECEITA"),
                "origem": _g(r, "DS_ORIGEM_RECEITA", "DS_FONTE_RECEITA"),
                "fonte": self.nome, "coletado_em": agora,
            })
            if ctx.limite and len(lote) >= ctx.limite:
                break
        n += db.upsert(ctx.con, "campanha_receita", lote, ("id",))
        return n

    def _despesas(self, ctx, url, ano, alvo, agora) -> int:
        _, stream, _ = abrir_membro(url, lambda m: m == f"despesas_contratadas_candidatos_{ano}_RJ.csv", ctx.http.client)
        lote, n = [], 0
        for r in _csv(stream):
            sq = _g(r, "SQ_CANDIDATO")
            if sq not in alvo:
                continue
            lote.append({
                "id": f"{ano}-" + (_g(r, "SQ_DESPESA") or self.id_hash(sq, r.get("NR_CPF_CNPJ_FORNECEDOR"), r.get("DT_DESPESA"), r.get("VR_DESPESA_CONTRATADA"))),
                "ano_eleicao": ano, "tse_sq_candidato": sq, "deputado_id": alvo[sq],
                "fornecedor_doc": mascarar_doc(_g(r, "NR_CPF_CNPJ_FORNECEDOR")),
                "fornecedor_nome": _g(r, "NM_FORNECEDOR_RFB", "NM_FORNECEDOR"),
                "valor": valor_br(_g(r, "VR_DESPESA_CONTRATADA")), "data": _g(r, "DT_DESPESA"),
                "descricao": _g(r, "DS_DESPESA", "DS_ORIGEM_DESPESA"),
                "fonte": self.nome, "coletado_em": agora,
            })
            if len(lote) >= 5000:
                n += db.upsert(ctx.con, "campanha_despesa", lote, ("id",)); lote = []
            if ctx.limite and n + len(lote) >= ctx.limite:
                break
        n += db.upsert(ctx.con, "campanha_despesa", lote, ("id",))
        return n
