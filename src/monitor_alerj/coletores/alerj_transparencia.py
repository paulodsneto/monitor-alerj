"""Portal da Transparência da ALERJ (https://transparencia.alerj.rj.gov.br, Laravel + Livewire).

- Servidores por gabinete: PDF da Resolução 178/2019, art. 2º (nome, "GAB.DEP. X", símbolo,
  vencimentos). A folha estruturada do portal não traz a lotação; o PDF traz.
- Contratos e diárias da ALERJ: as telas têm "Exportar resultados", uma ação Livewire assíncrona
  (método export*, poll em checkExport, downloadExport devolve redirect para o CSV).

Não coberto aqui: verba de gabinete (DOCIGP, https://docigp.alerj.rj.gov.br/transparencia).
É Livewire com lazy-load que respondeu 500 sem navegador; precisa de Playwright (fase 2).

LGPD: nome e remuneração de servidor são públicos por lei (LAI). Uso restrito ao cruzamento com
fornecedores/doadores; sem enriquecimento por CPF.
"""
from __future__ import annotations

import csv
import html as htmllib
import io
import json
import re
import time

import pdfplumber

from .. import db
from ..nomes import Resolvedor
from .base import Coletor, Contexto, so_digitos, valor_br

PORTAL = "https://transparencia.alerj.rj.gov.br"
RES178 = "https://www2.alerj.rj.gov.br/leideacesso/verArquivo.asp?idArquivo=2996"


class AlerjServidoresGabinete(Coletor):
    nome = "alerj_servidores_gabinete"
    intervalo_horas = 72
    descricao = "ALERJ: servidores lotados em cada gabinete (PDF Res. 178/2019)"
    depende_de = ("alerj_deputados", "tse")

    def coletar(self, ctx: Contexto) -> int:
        resp = ctx.http.get(RES178)
        versao = resp.headers.get("last-modified") or str(len(resp.content))
        if db.ler_cursor(ctx.con, self.nome) == versao and not ctx.desde:
            return 0  # PDF não mudou
        res, agora, linhas = Resolvedor(ctx.con), db.agora(), []
        with pdfplumber.open(io.BytesIO(resp.content)) as pdf:
            for page in pdf.pages:
                for row in page.extract_table() or []:
                    if not row or len(row) < 4 or not row[0] or row[0].strip().upper() == "NOME":
                        continue
                    nome, lotacao, simbolo, venc = (c.strip() if c else None for c in row[:4])
                    gab = re.sub(r"^GAB\.?\s*DEP\.?\s*", "", lotacao or "", flags=re.I).strip()
                    linhas.append({
                        "id": self.id_hash(nome, lotacao, simbolo), "deputado_id": res.resolver(gab, self.nome) if gab else None,
                        "nome": nome, "cargo": simbolo, "lotacao": lotacao, "competencia": versao,
                        "remuneracao": valor_br(venc), "fonte": self.nome, "coletado_em": agora,
                    })
        if len(linhas) < 500:
            raise RuntimeError(f"PDF da Res. 178 com {len(linhas)} linhas: layout mudou?")
        # retrato atual: substitui o anterior (quem saiu do gabinete sai da tabela; o bruto fica no arquivo)
        ctx.con.execute("DELETE FROM servidor_gabinete WHERE fonte=?", (self.nome,))
        n = db.upsert(ctx.con, "servidor_gabinete", linhas, ("id",))
        db.gravar_cursor(ctx.con, self.nome, versao)
        ctx.con.commit()
        return n


def livewire_export(ctx: Contexto, pagina: str, metodo: str | None = None, max_polls: int = 20) -> bytes:
    """Reproduz o botão 'Exportar resultados' de uma tela Livewire e devolve o arquivo."""
    t = ctx.http.get(pagina, arquivar=False).text
    csrf = re.search(r'data-csrf="([^"]+)"', t).group(1)
    upd = re.search(r'data-update-uri="([^"]+)"', t).group(1)
    if not upd.startswith("http"):
        upd = PORTAL + upd
    snaps = [htmllib.unescape(s) for s in re.findall(r'wire:snapshot="([^"]+)"', t)]
    if metodo is None:
        m = re.search(r'wire:click(?:\.prevent)?="(export\w*)', t)
        if not m:
            raise RuntimeError(f"método de exportação não encontrado em {pagina}")
        metodo = m.group(1)
    # o componente certo é o que declara o estado de exportação
    snap = next((s for s in snaps if "export" in s.lower()), snaps[0])

    def chamar(snapshot: str, m: str) -> dict:
        corpo = {"_token": csrf, "components": [{"snapshot": snapshot, "updates": {}, "calls": [{"path": "", "method": m, "params": []}]}]}
        r = ctx.http.post(upd, json=corpo, arquivar=False,
                          headers={"X-Livewire": "1", "Accept": "application/json", "Referer": pagina})
        return r.json()["components"][0]

    c = chamar(snap, metodo)
    for _ in range(max_polls):
        eff = c.get("effects", {})
        if eff.get("redirect"):
            return ctx.http.get(eff["redirect"]).content
        estado = json.loads(c["snapshot"]).get("data", {}).get("exportStatus")
        if estado == "finished":
            c = chamar(c["snapshot"], "downloadExport")
            continue
        time.sleep(2)
        c = chamar(c["snapshot"], "checkExport")
    raise RuntimeError(f"exportação não concluiu em {pagina}")


class AlerjContratos(Coletor):
    nome = "alerj_contratos"
    intervalo_horas = 168
    descricao = "ALERJ: contratos da própria Assembleia (export CSV do portal)"

    def coletar(self, ctx: Contexto) -> int:
        pagina = f"{PORTAL}/orcamento-e-financas/contratos/dados"
        bruto = livewire_export(ctx, pagina, "exportContracts")
        leitor = csv.DictReader(io.StringIO(bruto.decode("utf-8-sig", "replace")), delimiter=";")
        agora, linhas = db.agora(), []
        for r in leitor:
            r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
            num = r.get("Número original")
            doc = so_digitos(r.get("CPF/CNPJ do contratado"))
            linhas.append({
                "id": f"alerj-{self.id_hash(num, doc, r.get('Objeto'), r.get('Competência'))}", "origem": "alerj",
                "orgao_doc": None, "orgao_nome": r.get("Nome contratante") or "ASSEMBLEIA LEGISLATIVA", "esfera": "estadual",
                "municipio": None, "modalidade": r.get("Modalidade de licitação"), "objeto": r.get("Objeto"),
                "fornecedor_doc": doc if doc and len(doc) == 14 else None, "fornecedor_nome": r.get("Nome do contratado"),
                "valor": valor_br(r.get("Valor do contrato")), "data_publicacao": None,
                "data_assinatura": r.get("Data início") or None, "url": pagina, "fonte": self.nome, "coletado_em": agora,
            })
        n = db.upsert(ctx.con, "contratacao", linhas, ("id",))
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return n
