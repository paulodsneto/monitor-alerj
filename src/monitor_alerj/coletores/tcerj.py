"""TCE-RJ, API aberta: https://dados.tcerj.tc.br/api/v1/openapi.json

Sem filtro por data: só `ano`, `municipio` e paginação `inicio`/`limite`. O campo `Count`
é o tamanho da página, não o total. `jsonfull=true` ignora `limite` e devolve tudo.
Estratégia diária: ano corrente e anterior por endpoint, upsert por chave natural.
"""
from __future__ import annotations

import logging
from datetime import date

import httpx

from .. import db
from .base import Coletor, Contexto, so_digitos, valor_br

log = logging.getLogger("monitor_alerj")

API = "https://dados.tcerj.tc.br/api/v1"
PAGINA = 5000


def _registros(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return next((v for v in payload.values() if isinstance(v, list)), [])
    return []


def _buscar(ctx: Contexto, endpoint: str, inicio: int, limite: int, params: dict, pulados: list) -> list:
    """Uma página; se a API devolver 422 (registro com campo nulo quebra a validação da resposta
    do próprio TCE-RJ e derruba a página inteira), divide ao meio até isolar e pular o registro."""
    try:
        # páginas em massa (empenhos, contratos municipais) não vão para o arquivo bruto:
        # são reobtidas da API por ano e ocupariam GBs com a retenção padrão
        resp = ctx.http.get(f"{API}/{endpoint}", params={**params, "inicio": inicio, "limite": limite}, arquivar=False)
        return _registros(resp.json())
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 422:
            raise
        if limite == 1:
            pulados.append(inicio)
            return []
        meio = limite // 2
        return (_buscar(ctx, endpoint, inicio, meio, params, pulados)
                + _buscar(ctx, endpoint, inicio + meio, limite - meio, params, pulados))


def _paginar(ctx: Contexto, endpoint: str, **params):
    inicio, pulados = 0, []
    while True:
        regs = _buscar(ctx, endpoint, inicio, PAGINA, params, pulados)
        yield from regs
        if len(regs) + sum(1 for p in pulados if inicio <= p < inicio + PAGINA) < PAGINA:
            break
        if ctx.limite and inicio + PAGINA >= ctx.limite:
            break
        inicio += PAGINA
    if pulados:
        log.warning("%s %s: %d registro(s) pulados por defeito da API nas posições %s",
                    endpoint, params, len(pulados), pulados[:20])


def _cnpj(v):
    """Só guarda documento numérico completo; CPF mascarado (07*******11) fica como veio."""
    if not v:
        return None
    v = str(v).strip()
    return so_digitos(v) if "*" not in v else v


class TceRjContratosEstado(Coletor):
    nome = "tcerj_contratos_estado"
    intervalo_horas = 72
    descricao = "TCE-RJ: contratos do Estado (SIGA) e compras diretas"

    def coletar(self, ctx: Contexto) -> int:
        agora = db.agora()
        # contratos_estado não aceita ano: jsonfull traz a base toda (~28 MB). Uma vez por dia.
        regs = _registros(ctx.http.get(f"{API}/contratos_estado", params={"jsonfull": "true"}).json())
        if ctx.limite:
            regs = regs[-ctx.limite:]
        linhas = [{
            "id": f"tcerj-ce-{r.get('Contratacao') or self.id_hash(r.get('Processo'), r.get('CPFCNPJ'))}",
            "origem": "tcerj", "orgao_doc": None, "orgao_nome": r.get("Unidade"), "esfera": "estadual",
            "municipio": None, "modalidade": r.get("CriterioJulgamento"), "objeto": r.get("Objeto"),
            "fornecedor_doc": _cnpj(r.get("CPFCNPJ")), "fornecedor_nome": r.get("Fornecedor"),
            "valor": valor_br(r.get("ValorTotalContrato")), "data_publicacao": None,
            "data_assinatura": r.get("DataContratacao") or None, "url": r.get("Processo"),
            "fonte": self.nome, "coletado_em": agora,
        } for r in regs]
        n = db.upsert(ctx.con, "contratacao", linhas, ("id",))

        regs = _registros(ctx.http.get(f"{API}/compras_diretas_estado", params={"jsonfull": "true"}).json())
        if ctx.limite:
            regs = regs[-ctx.limite:]
        linhas = [{
            "id": f"tcerj-cd-{self.id_hash(r.get('Processo'), r.get('FornecedorVencedor'), r.get('ValorProcesso'), r.get('Objeto'))}",
            "origem": "tcerj", "orgao_doc": None, "orgao_nome": r.get("Unidade"), "esfera": "estadual",
            "municipio": None, "modalidade": r.get("Afastamento"), "objeto": r.get("Objeto"),
            "fornecedor_doc": None, "fornecedor_nome": r.get("FornecedorVencedor"),
            "valor": valor_br(r.get("ValorProcesso")), "data_publicacao": None,
            "data_assinatura": r.get("DataAprovacao") or None, "url": (r.get("Processo") or "").lstrip("*"),
            "fonte": self.nome, "coletado_em": agora,
        } for r in regs]
        n += db.upsert(ctx.con, "contratacao", linhas, ("id",))
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return n


class TceRjContratosMunicipio(Coletor):
    nome = "tcerj_contratos_municipio"
    intervalo_horas = 168
    descricao = "TCE-RJ: contratos dos municípios fluminenses (SIGFIS, exceto a capital)"

    def coletar(self, ctx: Contexto) -> int:
        agora, n = db.agora(), 0
        hoje = ctx.ate or date.today()
        for ano in (hoje.year - 1, hoje.year):
            lote = []
            for r in _paginar(ctx, "contratos_municipio", ano=ano):
                lote.append({
                    "id": f"tcerj-cm-{self.id_hash(r.get('Ente'), r.get('UnidadeGestora'), r.get('NumeroContrato'), r.get('AnoContrato'), r.get('CNPJCPFContratado'))}",
                    "origem": "tcerj", "orgao_doc": None, "orgao_nome": r.get("UnidadeGestora"),
                    "esfera": "municipal", "municipio": r.get("Ente"), "modalidade": r.get("Modalidade"),
                    "objeto": r.get("Objeto"), "fornecedor_doc": _cnpj(r.get("CNPJCPFContratado")),
                    "fornecedor_nome": r.get("Contratado"), "valor": valor_br(r.get("ValorContrato")),
                    "data_publicacao": r.get("DataPublicacao") or None,
                    "data_assinatura": r.get("DataAssinatura") or r.get("DataContrato") or None,
                    "url": r.get("ProcessoLicitatorio") or r.get("ProcessoDispensa"),
                    "fonte": self.nome, "coletado_em": agora,
                })
                if len(lote) >= 2000:
                    n += db.upsert(ctx.con, "contratacao", lote, ("id",)); lote = []
                    ctx.con.commit()
            n += db.upsert(ctx.con, "contratacao", lote, ("id",))
            ctx.con.commit()
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return n


class TceRjEmpenhoEstado(Coletor):
    nome = "tcerj_empenho_estado"
    intervalo_horas = 168
    descricao = "TCE-RJ: empenhos do Estado por favorecido (ano corrente e anterior)"

    def coletar(self, ctx: Contexto) -> int:
        agora, n = db.agora(), 0
        hoje = ctx.ate or date.today()
        for ano in (hoje.year - 1, hoje.year):
            lote = []
            for r in _paginar(ctx, "empenho_estado", ano=ano):
                lote.append({
                    "id": self.id_hash(r.get("Unidade"), r.get("Ano"), r.get("Mes"), r.get("NumeroEmpenho"), r.get("CPFCNPJ")),
                    "ano": r.get("Ano"), "mes": r.get("Mes"), "orgao_nome": r.get("Unidade"),
                    "numero_empenho": str(r.get("NumeroEmpenho")), "tipo_pessoa": r.get("TipoPessoa"),
                    "favorecido_doc": _cnpj(r.get("CPFCNPJ")), "funcao": r.get("Funcao"),
                    "empenhado": r.get("Empenhado"), "liquidado": r.get("Liquidado"), "pago": r.get("Pago"),
                    "fonte": self.nome, "coletado_em": agora,
                })
                if len(lote) >= 5000:
                    n += db.upsert(ctx.con, "empenho_estado", lote, ("id",)); lote = []
                    ctx.con.commit()
            n += db.upsert(ctx.con, "empenho_estado", lote, ("id",))
            ctx.con.commit()
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return n
