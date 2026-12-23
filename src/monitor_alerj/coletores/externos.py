"""Fontes externas de apoio: DOERJ (CKAN estadual), sanções (CGU) e cadastro de CNPJ.

DOERJ: https://dadosabertos.rj.gov.br/api/3/action/package_show?id=secc_doerj_<mmm>_<aaaa>
  Um JSON por dia ({data: {Parte: {Órgão: {Atos: {id_materia: [tipo, texto]}}}}}), publicado
  ~20h do próprio dia. Guardamos a Parte II (Legislativo) inteira e, das demais partes, só os atos
  que citam emenda parlamentar, deputado(a) ou um CNPJ/SEI já presente nas emendas.
CGU: download sem chave de CEIS e CNEP (snapshot diário completo, substitui o anterior).
CNPJ: minhareceita.org (sem chave; fallback BrasilAPI) só para CNPJs que aparecem nas outras
  fontes, com cache de 90 dias. Sócios PF vêm com CPF já mascarado pela Receita.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, timedelta

from .. import db
from .base import Coletor, Contexto, so_digitos

CKAN = "https://dadosabertos.rj.gov.br/api/3/action"
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
RELEVANTE = re.compile(r"emenda (parlamentar|impositiva)|deputad[oa] estadual|assembleia legislativa", re.I)


class Doerj(Coletor):
    nome = "doerj"
    descricao = "DOERJ: Parte II (Legislativo) e atos do Executivo que citam emendas/deputados/CNPJs"

    def coletar(self, ctx: Contexto) -> int:
        ini, fim = self.janela(ctx)
        if not ctx.desde and not db.ler_cursor(ctx.con, self.nome):
            ini = fim - timedelta(days=30)  # carga inicial: 30 dias (cada dia tem 1-2,5 MB)
        cnpjs = {r[0] for r in ctx.con.execute("SELECT DISTINCT beneficiario_doc FROM emenda WHERE beneficiario_doc IS NOT NULL")}
        seis = {r[0] for r in ctx.con.execute("SELECT DISTINCT processo_sei FROM emenda WHERE processo_sei IS NOT NULL")}
        agora, n, ultimo = db.agora(), 0, None
        meses = sorted({(d.year, d.month) for d in (ini + timedelta(days=i) for i in range((fim - ini).days + 1))})
        for ano, mes in meses:
            try:
                pkg = ctx.http.get(f"{CKAN}/package_show", params={"id": f"secc_doerj_{MESES[mes-1]}_{ano}"}, arquivar=False).json()
            except Exception:
                continue
            for rec in pkg.get("result", {}).get("resources", []):
                m = re.match(r"(\d{4}-\d{2}-\d{2})\.json$", rec.get("name", ""))
                if not m or not (ini.isoformat() <= m.group(1) <= fim.isoformat()):
                    continue
                n += self._dia(ctx, m.group(1), rec["url"], cnpjs, seis, agora)
                ultimo = max(ultimo or m.group(1), m.group(1))
                ctx.con.commit()
        if ultimo:
            db.gravar_cursor(ctx.con, self.nome, ultimo)
        ctx.con.commit()
        return n

    def _dia(self, ctx, dia, url, cnpjs, seis, agora) -> int:
        # o JSON do dia não é arquivado bruto (até 2,5 MB/dia); o que importa fica em doerj_ato
        dados = ctx.http.get(url, arquivar=False).json()
        linhas = []
        for _, partes in (dados or {}).items():
            for parte, orgaos in (partes or {}).items():
                legislativo = "Parte II" in parte
                for orgao, conteudo in (orgaos or {}).items():
                    for id_materia, ato in ((conteudo or {}).get("Atos") or {}).items():
                        tipo, texto = (ato + [None, None])[:2] if isinstance(ato, list) else (None, str(ato))
                        texto = texto or ""
                        if not legislativo:
                            docs = set(re.findall(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}", texto))
                            docs = {so_digitos(d) for d in docs}
                            sei = set(re.findall(r"SEI-\d{6}/\d{6}/\d{4}", texto))
                            if not (RELEVANTE.search(texto) or docs & cnpjs or sei & seis):
                                continue
                        linhas.append({
                            "id_materia": str(id_materia), "data": dia, "parte": parte, "orgao": orgao,
                            "tipo": tipo, "texto": texto[:200000], "fonte": self.nome, "coletado_em": agora,
                        })
        return db.upsert(ctx.con, "doerj_ato", linhas, ("id_materia",))


class CguSancoes(Coletor):
    nome = "cgu_sancoes"
    descricao = "CGU: CEIS e CNEP (empresas e pessoas sancionadas), download sem chave"

    def coletar(self, ctx: Contexto) -> int:
        agora, n = db.agora(), 0
        for cadastro in ("ceis", "cnep"):
            resp = None
            for atraso in range(0, 4):  # o arquivo do dia sai à noite: tenta hoje e dias anteriores
                d = (ctx.ate - timedelta(days=atraso)).strftime("%Y%m%d")
                try:
                    resp = ctx.http.get(f"https://portaldatransparencia.gov.br/download-de-dados/{cadastro}/{d}", arquivar=False)
                    break
                except Exception:
                    continue
            if resp is None:
                raise RuntimeError(f"{cadastro}: nenhum arquivo nos últimos 4 dias")
            z = zipfile.ZipFile(io.BytesIO(resp.content))
            membro = next(m for m in z.namelist() if m.lower().endswith(".csv"))
            leitor = csv.DictReader(io.TextIOWrapper(z.open(membro), encoding="latin-1"), delimiter=";")
            linhas = []
            for r in leitor:
                r = {k.strip().upper(): (v or "").strip() for k, v in r.items() if k}
                doc = so_digitos(r.get("CPF OU CNPJ DO SANCIONADO"))
                if not doc or len(doc) != 14:  # só PJ: CPF de pessoa sancionada não é necessário aqui
                    continue
                linhas.append({
                    "id": self.id_hash(cadastro, doc, r.get("DATA INÍCIO SANÇÃO"), r.get("ÓRGÃO SANCIONADOR"), r.get("CATEGORIA DA SANÇÃO")),
                    "cadastro": cadastro.upper(), "doc": doc,
                    "nome": r.get("NOME DO SANCIONADO") or r.get("RAZÃO SOCIAL - CADASTRO RECEITA"),
                    "orgao": r.get("ÓRGÃO SANCIONADOR"), "inicio": r.get("DATA INÍCIO SANÇÃO"),
                    "fim": r.get("DATA FINAL SANÇÃO"), "fundamento": (r.get("FUNDAMENTAÇÃO LEGAL") or r.get("CATEGORIA DA SANÇÃO") or "")[:500],
                    "fonte": self.nome, "coletado_em": agora,
                })
            ctx.con.execute("DELETE FROM sancao WHERE cadastro=?", (cadastro.upper(),))
            n += db.upsert(ctx.con, "sancao", linhas, ("id",))
            ctx.con.commit()
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return n


class Cnpj(Coletor):
    nome = "cnpj"
    descricao = "Receita (via minhareceita/BrasilAPI): cadastro e sócios dos CNPJs citados"
    depende_de = ("emendas_cgpof",)
    MAX_POR_EXECUCAO = 300
    VALIDADE_DIAS = 90

    def coletar(self, ctx: Contexto) -> int:
        corte = (date.today() - timedelta(days=self.VALIDADE_DIAS)).isoformat()
        # prioridade: CNPJs citados em alertas > beneficiários de emenda > fornecedores de campanha > doadores PJ > contratados
        alvo = [r[0] for r in ctx.con.execute("""
            WITH docs(doc, prio) AS (
                SELECT json_extract(evidencia, '$.cnpj'), 0 FROM alerta WHERE status NOT IN ('descartado','obsoleto')
                UNION ALL SELECT beneficiario_doc, 1 FROM emenda
                UNION ALL SELECT fornecedor_doc, 2 FROM campanha_despesa
                UNION ALL SELECT doador_doc, 3 FROM campanha_receita
                UNION ALL SELECT fornecedor_doc, 4 FROM contratacao WHERE esfera='estadual'
            )
            SELECT doc FROM docs WHERE length(doc)=14 AND doc NOT GLOB '*[^0-9]*'
              AND doc NOT IN (SELECT cnpj FROM empresa WHERE coletado_em >= ? AND natureza_juridica IS NOT NULL)
            GROUP BY doc ORDER BY MIN(prio) LIMIT ?""", (corte, min(self.MAX_POR_EXECUCAO, ctx.limite or 10**9)))]
        agora, n = db.agora(), 0
        for cnpj in alvo:
            dados = None
            for url in (f"https://minhareceita.org/{cnpj}", f"https://brasilapi.com.br/api/cnpj/v1/{cnpj}"):
                try:
                    dados = ctx.http.get(url, arquivar=False).json()
                    break
                except Exception:
                    continue
            if not dados or "cnpj" not in dados:
                continue
            db.upsert(ctx.con, "empresa", [{
                "cnpj": cnpj, "razao_social": dados.get("razao_social"), "nome_fantasia": dados.get("nome_fantasia"),
                "data_abertura": dados.get("data_inicio_atividade"), "situacao": dados.get("descricao_situacao_cadastral"),
                "cnae_principal": f"{dados.get('cnae_fiscal')} {dados.get('cnae_fiscal_descricao') or ''}".strip(),
                "natureza_juridica": str(dados.get("codigo_natureza_juridica") or "") or None,
                "municipio": dados.get("municipio"), "uf": dados.get("uf"),
                "logradouro": " ".join(str(dados.get(k) or "") for k in ("descricao_tipo_de_logradouro", "logradouro", "numero", "bairro")).strip(),
                "capital_social": dados.get("capital_social"), "fonte": self.nome, "coletado_em": agora,
            }], ("cnpj",))
            ctx.con.execute("DELETE FROM empresa_socio WHERE cnpj=?", (cnpj,))
            db.upsert(ctx.con, "empresa_socio", [{
                "cnpj": cnpj, "nome": s.get("nome_socio"), "doc_mascarado": s.get("cnpj_cpf_do_socio"),
                "qualificacao": s.get("qualificacao_socio"), "desde": s.get("data_entrada_sociedade"),
            } for s in (dados.get("qsa") or []) if s.get("nome_socio")], ("cnpj", "nome"))
            n += 1
            if n % 25 == 0:
                ctx.con.commit()
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return n
