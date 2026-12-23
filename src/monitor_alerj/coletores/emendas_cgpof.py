"""Emendas impositivas pela própria ALERJ (CGPOF), em JSON estático sem autenticação.

- https://cgpof.alerj.rj.gov.br/emendas/dados/anos.json -> emendas-<ano>.json
  (emenda, identificador, autor, valor, objeto, beneficiário, município, CNPJ, modalidade)
- https://cgpof.alerj.rj.gov.br/paineis/dados/indice.json e /paineis/dados-fixos/indice.json
  -> emendas-impositivas-<ano>.json: execução vinda do SIAFE-Rio (várias linhas por emenda,
  uma por fonte/modalidade de despesa; somamos por emenda), com processo SEI e IBGE.
Incremental: o campo `atualizado` dos índices; só baixa o arquivo quando ele muda (poupa egress).
"""
from __future__ import annotations

import json
from collections import defaultdict

from .. import db
from ..nomes import Resolvedor
from .base import Coletor, Contexto, so_digitos

BASE = "https://cgpof.alerj.rj.gov.br"


def _linhas(payload) -> list[dict]:
    cols = [c["chave"] for c in payload["colunas"]]
    return [dict(zip(cols, r)) for r in payload["linhas"]]


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


class EmendasCgpof(Coletor):
    nome = "emendas_cgpof"
    descricao = "ALERJ/CGPOF: emendas impositivas com beneficiário, CNPJ, SEI e execução"
    depende_de = ("alerj_deputados", "tse")

    def coletar(self, ctx: Contexto) -> int:
        vistos = json.loads(db.ler_cursor(ctx.con, self.nome) or "{}") if not ctx.desde else {}
        res = Resolvedor(ctx.con)
        agora, total = db.agora(), 0

        anos = ctx.http.get(f"{BASE}/emendas/dados/anos.json").json()
        for item in anos:
            chave = f"emendas/{item['arquivo']}"
            if vistos.get(chave) == item.get("atualizado"):
                continue
            url = f"{BASE}/emendas/dados/{item['arquivo']}"
            dados = ctx.http.get(url).json()
            linhas = []
            for r in _linhas(dados):
                if not r.get("identificador"):
                    continue
                linhas.append({
                    "id": str(r["identificador"]), "ano": dados.get("ano") or item["ano"],
                    "deputado_id": res.resolver(r.get("autor"), "emendas_cgpof"),
                    "autor_nome": r.get("autor"), "tipo": "individual impositiva",
                    "objeto": r.get("objeto"), "beneficiario_doc": so_digitos(r.get("cnpj")),
                    "beneficiario_nome": r.get("beneficiario"), "municipio": r.get("municipio"),
                    "orgao_executor": r.get("uo"), "valor_previsto": _num(r.get("valor")),
                    "situacao": " | ".join(x for x in (r.get("modalidade"), r.get("categoria")) if x) or None,
                    "fonte": self.nome, "url_origem": url, "coletado_em": agora,
                })
                if ctx.limite and len(linhas) >= ctx.limite:
                    break
            total += db.upsert(ctx.con, "emenda", linhas, ("id",))
            vistos[chave] = item.get("atualizado")
            ctx.con.commit()

        for indice in ("paineis/dados", "paineis/dados-fixos"):
            for item in ctx.http.get(f"{BASE}/{indice}/indice.json").json():
                if not item["id"].startswith("emendas-impositivas-"):
                    continue
                chave = f"{indice}/{item['arquivo']}"
                if vistos.get(chave) == item.get("atualizado"):
                    continue
                total += self._execucao(ctx, f"{BASE}/{indice}/{item['arquivo']}", res, agora)
                vistos[chave] = item.get("atualizado")
                ctx.con.commit()

        # autor sem vínculo (ex.: ex-deputado só resolvível depois da carga do TSE): tenta de novo
        for r in ctx.con.execute("SELECT DISTINCT autor_nome FROM emenda WHERE deputado_id IS NULL AND autor_nome IS NOT NULL").fetchall():
            dep = res.resolver(r[0], "emendas_cgpof")
            if dep:
                ctx.con.execute("UPDATE emenda SET deputado_id=? WHERE deputado_id IS NULL AND autor_nome=?", (dep, r[0]))
        db.gravar_cursor(ctx.con, self.nome, json.dumps(vistos))
        ctx.con.commit()
        return total

    def _execucao(self, ctx: Contexto, url: str, res: Resolvedor, agora: str) -> int:
        soma = defaultdict(lambda: {"emp": 0.0, "liq": 0.0, "pag": 0.0, "dot": 0.0})
        meta = {}
        for r in _linhas(ctx.http.get(url).json()):
            cod = str(r.get("cd_indicador_emenda") or r.get("cod_emenda") or "").strip()
            if not cod:
                continue
            s = soma[cod]
            s["emp"] += _num(r.get("despesas_empenhadas"))
            s["liq"] += _num(r.get("despesas_liquidadas"))
            s["pag"] += _num(r.get("despesas_pagas"))
            s["dot"] += _num(r.get("dotacao_atualizada"))
            meta.setdefault(cod, r)
        n = 0
        for cod, s in soma.items():
            r = meta[cod]
            sei = r.get("processo_sei") if r.get("processo_sei") not in (None, "", "NULL") else None
            existe = ctx.con.execute("SELECT 1 FROM emenda WHERE id=?", (cod,)).fetchone()
            if existe:
                ctx.con.execute(
                    "UPDATE emenda SET valor_empenhado=?, valor_liquidado=?, valor_pago=?, "
                    "processo_sei=COALESCE(?, processo_sei), "
                    "deputado_id=COALESCE(deputado_id, ?) WHERE id=?",
                    (s["emp"], s["liq"], s["pag"], sei, res.resolver(r.get("nm_deputado"), "emendas_cgpof"), cod),
                )
            else:
                db.upsert(ctx.con, "emenda", [{
                    "id": cod, "ano": int(r["exercicio"]) if str(r.get("exercicio", "")).isdigit() else None,
                    "deputado_id": res.resolver(r.get("nm_deputado"), "emendas_cgpof"),
                    "autor_nome": r.get("nm_deputado"), "tipo": "individual impositiva",
                    "objeto": r.get("nm_objeto") or r.get("nm_emenda"), "beneficiario_doc": None,
                    "beneficiario_nome": r.get("nm_destinatario"), "municipio": r.get("nm_municipio"),
                    "orgao_executor": r.get("nm_uo"), "valor_previsto": r.get("valor"),
                    "valor_empenhado": s["emp"], "valor_liquidado": s["liq"], "valor_pago": s["pag"],
                    "situacao": r.get("modalidade"), "processo_sei": sei,
                    "fonte": self.nome, "url_origem": url, "coletado_em": agora,
                }], ("id",))
            n += 1
        return n
