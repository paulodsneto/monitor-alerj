"""Exporta a versão PÚBLICA dos dados para o site estático (site/dados/).

Saídas:
  meta.json       atualização, contagens, saúde das fontes, regras, lacunas
  alertas.json    alertas publicáveis (política em regras.PUBLICACAO)
  catalogo.json   conjuntos de dados, chaves de cruzamento, cruzamentos e fichas prontos (SQL DuckDB)
  *.parquet       tabelas para consulta no navegador (DuckDB-WASM lê por HTTP Range)

Minimização (LGPD), aplicada aqui e não no banco interno:
  - pessoa física nunca sai com nome nem documento: vira "Pessoa física" (doador, fornecedor,
    contratado, sócio, favorecido de empenho). Pessoa jurídica e deputado saem como publicados;
  - servidores de gabinete saem só agregados por gabinete (quantidade e remuneração);
  - bens declarados: tipo e valor, sem a descrição (que costuma trazer endereço e placa);
  - nada de CPF, nem em hash, nem mascarado.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb

from . import config, db
from .regras import COMO_VERIFICAR, MOTIVO_REVISAO, PUBLICACAO, REGRAS

PJ = r"regexp_full_match(coalesce({c}, ''), '\d{{14}}')"
MUN = "upper(strip_accents(trim(regexp_replace(coalesce({c}, ''), '\\s*-\\s*RJ$', ''))))"


def pj(c: str) -> str:
    return PJ.format(c=c)


def mun(c: str) -> str:
    return MUN.format(c=c)


# --- conjuntos de dados públicos ---------------------------------------------------------
# chave -> tipos de chave de cruzamento: deputado | cnpj | municipio | emenda
DATASETS = [
    {
        "id": "deputados", "titulo": "Deputados", "descricao": "Deputados da legislatura (em exercício e que já exerceram).",
        "chaves": {"deputado": "id"},
        "sql": "SELECT id, nome, partido, situacao, email, pagina_url, foto_url FROM s.deputado",
    },
    {
        "id": "emendas", "titulo": "Emendas impositivas", "descricao": "Emendas individuais ao orçamento: autor, beneficiário, município e execução (SIAFE-Rio, via ALERJ/CGPOF).",
        "chaves": {"deputado": "deputado_id", "cnpj": "beneficiario_doc", "municipio": "municipio_norm", "emenda": "id"},
        "sql": f"""SELECT e.id, e.ano, e.deputado_id, d.nome AS deputado, e.objeto, e.beneficiario_doc, e.beneficiario_nome,
                        e.municipio, {mun('e.municipio')} AS municipio_norm, e.orgao_executor, e.valor_previsto,
                        e.valor_empenhado, e.valor_liquidado, e.valor_pago, e.situacao, e.processo_sei
                   FROM s.emenda e LEFT JOIN s.deputado d ON d.id = e.deputado_id""",
    },
    {
        "id": "empenhos_emenda", "titulo": "Empenhos das emendas", "descricao": "Cada nota de empenho emitida para uma emenda (SEPLAG).",
        "chaves": {"emenda": "emenda_id"},
        "sql": "SELECT emenda_id, empenho, descricao, empenhado, liquidado, pago, posicao FROM s.emenda_empenho",
    },
    {
        "id": "proposicoes", "titulo": "Proposições e leis", "descricao": "Projetos, indicações, requerimentos e leis, uma linha por autor.",
        "chaves": {"deputado": "deputado_id"},
        "sql": """SELECT p.id, p.tipo, p.numero, p.ano, p.ementa, p.data_apresentacao, p.situacao, p.regime, p.url,
                         a.autor_nome, a.deputado_id, a.principal
                    FROM s.proposicao p JOIN s.proposicao_autor a ON a.proposicao_id = p.id""",
    },
    {
        "id": "pauta", "titulo": "Pauta do plenário", "descricao": "Itens da Ordem do Dia da ALERJ.",
        "chaves": {"deputado": "deputado_id"},
        "sql": "SELECT data, ordem, sessao, fase, tipo_prop, numero, ano, autoria, deputado_id, ementa FROM s.pauta_item",
    },
    {
        "id": "faltas", "titulo": "Faltas mensais", "descricao": "Faltas em sessões deliberativas, publicadas mensalmente pela ALERJ.",
        "chaves": {"deputado": "deputado_id"},
        "sql": "SELECT competencia, deputado_id, nome_fonte, faltas, dias FROM s.falta_mensal",
    },
    {
        "id": "gabinetes", "titulo": "Gabinetes (agregado)", "descricao": "Quantidade de servidores e soma de vencimentos por gabinete (Res. 178/2019). Nomes não são publicados aqui.",
        "chaves": {"deputado": "deputado_id"},
        "sql": """SELECT deputado_id, COUNT(*) AS servidores, SUM(remuneracao) AS vencimentos_total,
                         MAX(remuneracao) AS maior_vencimento, MAX(competencia) AS versao_fonte
                    FROM s.servidor_gabinete WHERE deputado_id IS NOT NULL GROUP BY deputado_id""",
    },
    {
        "id": "campanha_receitas", "titulo": "Receitas de campanha", "descricao": "Doações recebidas nas eleições de 2022 e 2026 (TSE). Doador pessoa física aparece sem nome.",
        "chaves": {"deputado": "deputado_id", "cnpj": "doador_doc"},
        "sql": f"""SELECT ano_eleicao, deputado_id,
                          CASE WHEN {pj('doador_doc')} THEN doador_doc END AS doador_doc,
                          CASE WHEN {pj('doador_doc')} THEN doador_nome ELSE 'Pessoa física' END AS doador_nome,
                          valor, data, origem
                     FROM s.campanha_receita WHERE deputado_id IS NOT NULL""",
    },
    {
        "id": "campanha_despesas", "titulo": "Despesas de campanha", "descricao": "Fornecedores contratados nas campanhas de 2022 e 2026 (TSE). Fornecedor pessoa física aparece sem nome.",
        "chaves": {"deputado": "deputado_id", "cnpj": "fornecedor_doc"},
        "sql": f"""SELECT ano_eleicao, deputado_id,
                          CASE WHEN {pj('fornecedor_doc')} THEN fornecedor_doc END AS fornecedor_doc,
                          CASE WHEN {pj('fornecedor_doc')} THEN fornecedor_nome ELSE 'Pessoa física' END AS fornecedor_nome,
                          valor, data, descricao
                     FROM s.campanha_despesa WHERE deputado_id IS NOT NULL""",
    },
    {
        "id": "contratos", "titulo": "Contratos públicos", "descricao": "Contratos e compras diretas do Estado, contratos dos municípios (TCE-RJ) e da ALERJ.",
        "chaves": {"cnpj": "fornecedor_doc", "municipio": "municipio_norm"},
        "sql": f"""SELECT id, origem, esfera, orgao_nome, municipio, {mun('municipio')} AS municipio_norm, modalidade, objeto,
                          CASE WHEN {pj('fornecedor_doc')} THEN fornecedor_doc END AS fornecedor_doc,
                          CASE WHEN {pj('fornecedor_doc')} OR fornecedor_doc IS NULL THEN fornecedor_nome ELSE 'Pessoa física' END AS fornecedor_nome,
                          valor, substr(data_assinatura, 1, 10) AS data_assinatura, url AS processo
                     FROM s.contratacao""",
    },
    {
        "id": "empenhos_estado", "titulo": "Empenhos do Estado", "descricao": "Empenhos do Governo do Estado por favorecido e mês (TCE-RJ). Favorecido pessoa física aparece sem documento.",
        "chaves": {"cnpj": "favorecido_doc"},
        "sql": f"""SELECT ano, mes, orgao_nome, numero_empenho, tipo_pessoa,
                          CASE WHEN {pj('favorecido_doc')} THEN favorecido_doc END AS favorecido_doc,
                          funcao, empenhado, liquidado, pago
                     FROM s.empenho_estado""",
    },
    {
        "id": "sancoes", "titulo": "Sanções (CEIS/CNEP)", "descricao": "Pessoas jurídicas sancionadas, cadastros da CGU.",
        "chaves": {"cnpj": "doc"},
        "sql": "SELECT cadastro, doc, nome, orgao, inicio, fim, fundamento FROM s.sancao",
    },
    {
        "id": "empresas", "titulo": "Cadastro de CNPJ", "descricao": "Dados da Receita Federal dos CNPJs que aparecem nas outras bases.",
        "chaves": {"cnpj": "cnpj", "municipio": "municipio_norm"},
        "sql": f"""SELECT cnpj, razao_social, nome_fantasia, data_abertura, situacao, cnae_principal, natureza_juridica,
                          municipio, {mun('municipio')} AS municipio_norm, uf, logradouro, capital_social
                     FROM s.empresa""",
    },
    {
        "id": "socios", "titulo": "Sócios (QSA)", "descricao": "Quadro societário dos CNPJs. Sócio pessoa física aparece sem nome.",
        "chaves": {"cnpj": "cnpj"},
        "sql": f"""SELECT cnpj, CASE WHEN {pj('doc_mascarado')} THEN nome ELSE 'Pessoa física' END AS socio,
                          CASE WHEN {pj('doc_mascarado')} THEN doc_mascarado END AS socio_cnpj, qualificacao, desde
                     FROM s.empresa_socio""",
    },
    {
        "id": "bens_deputados", "titulo": "Bens declarados (deputados)", "descricao": "Bens declarados ao TSE pelos deputados: tipo e valor.",
        "chaves": {"deputado": "deputado_id"},
        "sql": """SELECT c.deputado_id, c.ano_eleicao, b.tipo, b.valor
                    FROM s.candidato_bem b JOIN s.candidato c ON c.sq_candidato = b.sq_candidato
                   WHERE c.deputado_id IS NOT NULL""",
    },
]

# --- cruzamentos prontos -----------------------------------------------------------------
# Macros: {{dep:COL}} {{ano:COL}} {{cnpj:COL}} {{mun:COL}} viram filtro (ou TRUE se vazio).
CRUZAMENTOS = [
    {
        "id": "emenda_x_contratos", "titulo": "Beneficiários de emenda que também têm contratos públicos",
        "descricao": "Entidades que recebem emenda do deputado e também são contratadas pelo Estado, por municípios ou pela ALERJ.",
        "filtros": ["dep", "ano"],
        "sql": """SELECT e.deputado, e.ano, e.beneficiario_nome, e.beneficiario_doc, SUM(e.valor_previsto) AS valor_emendas,
                         COUNT(DISTINCT c.id) AS contratos, SUM(DISTINCT c.valor) AS valor_contratos,
                         string_agg(DISTINCT coalesce(c.orgao_nome, c.municipio), '; ') AS contratantes
                    FROM emendas e JOIN contratos c ON c.fornecedor_doc = e.beneficiario_doc
                   WHERE {{dep:e.deputado_id}} AND {{ano:e.ano}}
                   GROUP BY ALL ORDER BY valor_emendas DESC""",
    },
    {
        "id": "emenda_x_empenhos", "titulo": "Beneficiários de emenda que recebem outros pagamentos do Estado",
        "descricao": "Soma do que o Estado empenhou e pagou aos beneficiários de emenda, por qualquer motivo.",
        "filtros": ["dep", "ano"],
        "sql": """WITH ben AS (SELECT deputado, beneficiario_doc, any_value(beneficiario_nome) AS beneficiario,
                                      SUM(valor_previsto) AS valor_emendas
                                 FROM emendas WHERE beneficiario_doc IS NOT NULL AND {{dep:deputado_id}} AND {{ano:ano}} GROUP BY ALL)
                  SELECT b.deputado, b.beneficiario, b.beneficiario_doc, b.valor_emendas,
                         SUM(p.empenhado) AS empenhado_estado, SUM(p.pago) AS pago_estado,
                         string_agg(DISTINCT p.orgao_nome, '; ') AS orgaos
                    FROM ben b JOIN empenhos_estado p ON p.favorecido_doc = b.beneficiario_doc
                   GROUP BY ALL ORDER BY pago_estado DESC""",
    },
    {
        "id": "campanha_x_dinheiro_publico", "titulo": "Fornecedores de campanha que depois receberam dinheiro público",
        "descricao": "Empresas pagas pela campanha do deputado que aparecem como beneficiárias de emenda ou contratadas.",
        "filtros": ["dep"],
        "sql": """WITH f AS (SELECT deputado_id, fornecedor_doc, any_value(fornecedor_nome) AS fornecedor,
                                    SUM(valor) AS valor_campanha, string_agg(DISTINCT CAST(ano_eleicao AS VARCHAR), ',') AS eleicoes
                               FROM campanha_despesas WHERE fornecedor_doc IS NOT NULL AND {{dep:deputado_id}} GROUP BY ALL)
                  SELECT d.nome AS deputado, f.fornecedor, f.fornecedor_doc, f.eleicoes, f.valor_campanha,
                         (SELECT COUNT(*) FROM emendas e WHERE e.beneficiario_doc = f.fornecedor_doc) AS emendas_recebidas,
                         (SELECT COUNT(*) FROM contratos c WHERE c.fornecedor_doc = f.fornecedor_doc) AS contratos,
                         (SELECT SUM(valor) FROM contratos c WHERE c.fornecedor_doc = f.fornecedor_doc) AS valor_contratos
                    FROM f JOIN deputados d ON d.id = f.deputado_id
                   WHERE emendas_recebidas > 0 OR contratos > 0
                   ORDER BY valor_contratos DESC NULLS LAST""",
    },
    {
        "id": "emenda_x_cadastro", "titulo": "Situação cadastral dos beneficiários de emenda",
        "descricao": "Abertura, situação na Receita e sanções vigentes de quem recebe emenda (só pessoas jurídicas privadas).",
        "filtros": ["dep", "ano"],
        "sql": """SELECT e.deputado, e.id AS emenda, e.ano, e.beneficiario_nome, e.beneficiario_doc, e.valor_previsto,
                         emp.data_abertura, emp.situacao, emp.cnae_principal,
                         (SELECT string_agg(s.cadastro || ' ' || coalesce(s.orgao,''), '; ') FROM sancoes s WHERE s.doc = e.beneficiario_doc) AS sancoes
                    FROM emendas e JOIN empresas emp ON emp.cnpj = e.beneficiario_doc
                   WHERE coalesce(emp.natureza_juridica, '') NOT LIKE '1%' AND {{dep:e.deputado_id}} AND {{ano:e.ano}}
                   ORDER BY emp.data_abertura DESC""",
    },
    {
        "id": "municipio_emendas_x_contratos", "titulo": "Emendas por município e contratos do município",
        "descricao": "Quanto cada município recebe em emendas e quanto contrata, com os maiores fornecedores locais.",
        "filtros": ["mun", "ano"],
        "sql": """WITH em AS (SELECT municipio_norm, any_value(municipio) AS municipio, COUNT(*) AS emendas,
                                     COUNT(DISTINCT deputado_id) AS deputados, SUM(valor_previsto) AS valor_emendas, SUM(valor_pago) AS pago
                                FROM emendas WHERE municipio_norm <> '' AND {{mun:municipio_norm}} AND {{ano:ano}} GROUP BY 1),
                       ct AS (SELECT municipio_norm, COUNT(*) AS contratos, SUM(valor) AS valor_contratos
                                FROM contratos WHERE esfera = 'municipal' GROUP BY 1)
                  SELECT em.municipio, em.emendas, em.deputados, em.valor_emendas, em.pago, ct.contratos, ct.valor_contratos
                    FROM em LEFT JOIN ct USING (municipio_norm) ORDER BY em.valor_emendas DESC""",
    },
    {
        "id": "painel_deputados", "titulo": "Painel comparativo dos deputados",
        "descricao": "Produção legislativa, faltas, emendas, gabinete e alertas lado a lado.",
        "filtros": ["ano"],
        "sql": """SELECT d.nome, d.partido,
                         (SELECT COUNT(DISTINCT id) FROM proposicoes p WHERE p.deputado_id = d.id AND p.tipo IN ('PL','PLC','PEC')) AS projetos,
                         (SELECT COUNT(DISTINCT id) FROM proposicoes p WHERE p.deputado_id = d.id AND p.tipo IN ('LEI','LC')) AS leis,
                         (SELECT COUNT(DISTINCT id) FROM proposicoes p WHERE p.deputado_id = d.id AND p.tipo = 'REQINF') AS pedidos_informacao,
                         (SELECT SUM(faltas) FROM faltas f WHERE f.deputado_id = d.id) AS faltas,
                         (SELECT SUM(valor_previsto) FROM emendas e WHERE e.deputado_id = d.id AND {{ano:e.ano}}) AS valor_emendas,
                         (SELECT SUM(valor_pago) FROM emendas e WHERE e.deputado_id = d.id AND {{ano:e.ano}}) AS emendas_pagas,
                         (SELECT servidores FROM gabinetes g WHERE g.deputado_id = d.id) AS servidores_gabinete,
                         (SELECT COUNT(*) FROM alertas a WHERE a.deputado_id = d.id) AS alertas
                    FROM deputados d WHERE d.situacao = 'exercicio' ORDER BY d.nome""",
    },
]

# --- fichas (busca guiada) ---------------------------------------------------------------
FICHAS = {
    "deputado": [
        {"titulo": "Emendas", "sql": "SELECT ano, id AS emenda, objeto, beneficiario_nome, beneficiario_doc, municipio, valor_previsto, valor_pago, processo_sei FROM emendas WHERE {{dep:deputado_id}} ORDER BY ano DESC, valor_previsto DESC"},
        {"titulo": "Emendas por município", "sql": "SELECT municipio, COUNT(*) AS emendas, SUM(valor_previsto) AS valor, SUM(valor_pago) AS pago FROM emendas WHERE {{dep:deputado_id}} GROUP BY 1 ORDER BY valor DESC"},
        {"titulo": "Proposições", "sql": "SELECT tipo, numero, ano, data_apresentacao, ementa, regime, url FROM proposicoes WHERE {{dep:deputado_id}} ORDER BY data_apresentacao DESC NULLS LAST"},
        {"titulo": "Na pauta do plenário", "sql": "SELECT data, sessao, fase, tipo_prop, numero, ano, ementa FROM pauta WHERE {{dep:deputado_id}} ORDER BY data DESC"},
        {"titulo": "Faltas", "sql": "SELECT competencia, faltas, dias FROM faltas WHERE {{dep:deputado_id}} ORDER BY competencia DESC"},
        {"titulo": "Maiores fornecedores de campanha", "sql": "SELECT ano_eleicao, fornecedor_nome, fornecedor_doc, SUM(valor) AS valor FROM campanha_despesas WHERE {{dep:deputado_id}} GROUP BY ALL ORDER BY valor DESC LIMIT 50"},
        {"titulo": "Receitas de campanha por origem", "sql": "SELECT ano_eleicao, origem, COUNT(*) AS doacoes, SUM(valor) AS valor FROM campanha_receitas WHERE {{dep:deputado_id}} GROUP BY ALL ORDER BY ano_eleicao, valor DESC"},
        {"titulo": "Gabinete", "sql": "SELECT servidores, vencimentos_total, maior_vencimento FROM gabinetes WHERE {{dep:deputado_id}}"},
        {"titulo": "Bens declarados", "sql": "SELECT ano_eleicao, tipo, COUNT(*) AS itens, SUM(valor) AS valor FROM bens_deputados WHERE {{dep:deputado_id}} GROUP BY ALL ORDER BY ano_eleicao DESC, valor DESC"},
        {"titulo": "Alertas", "sql": "SELECT severidade, titulo, primeiro_em FROM alertas WHERE {{dep:deputado_id}} ORDER BY primeiro_em DESC"},
    ],
    "cnpj": [
        {"titulo": "Cadastro", "sql": "SELECT razao_social, nome_fantasia, data_abertura, situacao, cnae_principal, natureza_juridica, municipio, uf, logradouro, capital_social FROM empresas WHERE {{cnpj:cnpj}}"},
        {"titulo": "Sócios", "sql": "SELECT socio, socio_cnpj, qualificacao, desde FROM socios WHERE {{cnpj:cnpj}}"},
        {"titulo": "Emendas recebidas", "sql": "SELECT ano, id AS emenda, deputado, objeto, municipio, valor_previsto, valor_pago, processo_sei FROM emendas WHERE {{cnpj:beneficiario_doc}} ORDER BY ano DESC"},
        {"titulo": "Contratos públicos", "sql": "SELECT esfera, orgao_nome, municipio, modalidade, objeto, valor, data_assinatura, processo FROM contratos WHERE {{cnpj:fornecedor_doc}} ORDER BY data_assinatura DESC NULLS LAST"},
        {"titulo": "Empenhos do Estado", "sql": "SELECT ano, orgao_nome, funcao, SUM(empenhado) AS empenhado, SUM(pago) AS pago FROM empenhos_estado WHERE {{cnpj:favorecido_doc}} GROUP BY ALL ORDER BY ano DESC, pago DESC"},
        {"titulo": "Fornecedor de campanha", "sql": "SELECT d.nome AS deputado, c.ano_eleicao, SUM(c.valor) AS valor FROM campanha_despesas c LEFT JOIN deputados d ON d.id = c.deputado_id WHERE {{cnpj:c.fornecedor_doc}} GROUP BY ALL"},
        {"titulo": "Doador de campanha", "sql": "SELECT d.nome AS deputado, r.ano_eleicao, r.origem, SUM(r.valor) AS valor FROM campanha_receitas r LEFT JOIN deputados d ON d.id = r.deputado_id WHERE {{cnpj:r.doador_doc}} GROUP BY ALL"},
        {"titulo": "Sanções", "sql": "SELECT cadastro, orgao, inicio, fim, fundamento FROM sancoes WHERE {{cnpj:doc}}"},
    ],
    "municipio": [
        {"titulo": "Emendas destinadas", "sql": "SELECT ano, deputado, beneficiario_nome, objeto, valor_previsto, valor_pago FROM emendas WHERE {{mun:municipio_norm}} ORDER BY ano DESC, valor_previsto DESC"},
        {"titulo": "Deputados que mais destinam", "sql": "SELECT deputado, COUNT(*) AS emendas, SUM(valor_previsto) AS valor, SUM(valor_pago) AS pago FROM emendas WHERE {{mun:municipio_norm}} GROUP BY 1 ORDER BY valor DESC"},
        {"titulo": "Maiores fornecedores do município", "sql": "SELECT fornecedor_nome, fornecedor_doc, COUNT(*) AS contratos, SUM(valor) AS valor FROM contratos WHERE esfera = 'municipal' AND {{mun:municipio_norm}} GROUP BY ALL ORDER BY valor DESC LIMIT 50"},
    ],
}


def aplicar_macros(sql: str, params: dict[str, str] | None = None) -> str:
    """Mesma regra do site (site/consulta.js): macro vira filtro com valor saneado, ou TRUE."""
    params = params or {}

    def troca(m: re.Match) -> str:
        tipo, col = m.group(1), m.group(2)
        v = (params.get(tipo) or "").strip()
        if not v:
            return "TRUE"
        if tipo == "ano":
            return f"{col} = {int(v)}" if v.isdigit() else "TRUE"
        if tipo == "cnpj":
            d = re.sub(r"\D", "", v)
            return f"{col} = '{d}'" if d else "TRUE"
        if tipo == "dep":
            return f"{col} = '{v}'" if re.fullmatch(r"[\w-]+", v) else "FALSE"
        if tipo == "mun":
            return f"{col} = upper(strip_accents('{v.replace(chr(39), chr(39) * 2)}'))"
        return "TRUE"

    return re.sub(r"\{\{(\w+):([\w.]+)\}\}", troca, sql)


def _alertas_publicos(con) -> list[dict]:
    regras = {r.codigo: r for r in REGRAS}
    linhas = con.execute("""
        SELECT a.id, a.regra, a.severidade, a.deputado_id, d.nome AS deputado, d.partido,
               a.titulo, a.detalhe, a.evidencia, a.primeiro_em, a.ultimo_em, a.status
          FROM alerta a LEFT JOIN deputado d ON d.id = a.deputado_id
         WHERE a.status NOT IN ('descartado', 'obsoleto')""").fetchall()
    out = []
    for r in linhas:
        pol = PUBLICACAO.get(r["regra"], "revisao")
        if pol == "revisao" and r["status"] != "confirmado":
            continue
        ev = json.loads(r["evidencia"] or "{}")
        out.append({
            "id": r["id"], "regra": r["regra"], "severidade": r["severidade"],
            "regra_descricao": regras[r["regra"]].descricao if r["regra"] in regras else r["regra"],
            "deputado_id": r["deputado_id"], "deputado": r["deputado"], "partido": r["partido"],
            "titulo": r["titulo"], "detalhe": r["detalhe"], "evidencia": ev,
            "como_verificar": COMO_VERIFICAR.get(r["regra"]), "primeiro_em": r["primeiro_em"],
            "ultimo_em": r["ultimo_em"], "revisado": r["status"] == "confirmado",
        })
    ordem = {"alta": 0, "atencao": 1, "info": 2}
    out.sort(key=lambda a: (ordem.get(a["severidade"], 9), a["primeiro_em"]), reverse=False)
    return out


def exportar(destino: Path | None = None) -> dict:
    destino = Path(destino or config.RAIZ / "site" / "dados")
    destino.mkdir(parents=True, exist_ok=True)
    con = db.conectar()
    db.inicializar(con)
    alertas = _alertas_publicos(con)

    duck = duckdb.connect()
    duck.execute("INSTALL sqlite; LOAD sqlite;")
    duck.execute(f"ATTACH '{config.DB_PATH}' AS s (TYPE sqlite, READ_ONLY)")
    contagens = {}
    for ds in DATASETS:
        arq = destino / f"{ds['id']}.parquet"
        duck.execute(f"COPY ({ds['sql']}) TO '{arq}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 50000)")
        contagens[ds["id"]] = duck.execute(f"SELECT COUNT(*) FROM read_parquet('{arq}')").fetchone()[0]
        ds["colunas"] = [c[0] for c in duck.execute(f"DESCRIBE SELECT * FROM read_parquet('{arq}')").fetchall()]
        ds["bytes"] = arq.stat().st_size
    # alertas também como tabela, para cruzar na consulta (arquivo sempre existe, mesmo vazio)
    (destino / "alertas.json").write_text(json.dumps(alertas, ensure_ascii=False), encoding="utf-8")
    duck.execute("CREATE TABLE alertas_pub (id VARCHAR, regra VARCHAR, severidade VARCHAR, deputado_id VARCHAR, deputado VARCHAR, titulo VARCHAR, primeiro_em VARCHAR)")
    duck.executemany("INSERT INTO alertas_pub VALUES (?,?,?,?,?,?,?)",
                     [[a[k] for k in ("id", "regra", "severidade", "deputado_id", "deputado", "titulo", "primeiro_em")] for a in alertas])
    duck.execute(f"COPY alertas_pub TO '{destino / 'alertas.parquet'}' (FORMAT parquet)")
    datasets = [{k: v for k, v in ds.items() if k != "sql"} for ds in DATASETS]
    datasets.append({"id": "alertas", "titulo": "Alertas publicados", "descricao": "Os alertas da página principal, como tabela.",
                     "chaves": {"deputado": "deputado_id"},
                     "colunas": ["id", "regra", "severidade", "deputado_id", "deputado", "titulo", "primeiro_em"],
                     "bytes": (destino / "alertas.parquet").stat().st_size})
    contagens["alertas"] = len(alertas)

    catalogo = {"datasets": datasets, "cruzamentos": CRUZAMENTOS, "fichas": FICHAS,
                "deputados": [dict(r) for r in con.execute(
                    "SELECT id, nome, partido, situacao FROM deputado ORDER BY situacao <> 'exercicio', nome")],
                "anos": [r[0] for r in con.execute("SELECT DISTINCT ano FROM emenda WHERE ano IS NOT NULL ORDER BY 1 DESC")],
                "municipios": [r[0] for r in duck.execute(
                    f"SELECT DISTINCT municipio_norm FROM read_parquet('{destino / 'emendas.parquet'}') WHERE municipio_norm <> '' ORDER BY 1").fetchall()]}
    (destino / "catalogo.json").write_text(json.dumps(catalogo, ensure_ascii=False), encoding="utf-8")

    from .relatorio import LACUNAS
    revisao = [k for k, v in PUBLICACAO.items() if v == "revisao"]
    regras_desc = {r.codigo: r.descricao for r in REGRAS}
    regras_sev = {r.codigo: r.severidade for r in REGRAS}
    meta = {
        "atualizado_em": db.agora(),
        "contagens": contagens,
        "fontes": [dict(r) for r in con.execute("""
            SELECT e.coletor, e.fim, e.status, e.registros FROM coleta_execucao e
              JOIN (SELECT coletor, MAX(id) id FROM coleta_execucao GROUP BY coletor) u USING (id) ORDER BY e.coletor""")],
        "regras": [{"codigo": r.codigo, "severidade": r.severidade, "descricao": r.descricao,
                    "publicacao": PUBLICACAO.get(r.codigo, "revisao"), "como_verificar": COMO_VERIFICAR.get(r.codigo)}
                   for r in REGRAS],
        # quantos alertas de regras "revisao" ainda aguardam um analista (não aparecem no site)
        "alertas_em_revisao": con.execute(
            f"SELECT COUNT(*) FROM alerta WHERE status IN ('novo','em_analise') AND regra IN ({','.join('?' * len(revisao))})",
            revisao).fetchone()[0] if revisao else 0,
        # fila de revisão: só agregados por regra. Deputado e detalhe ficam de fora de propósito:
        # o alerta ainda não foi conferido e pode ser homônimo.
        "revisao_por_regra": [
            {"regra": r["regra"], "descricao": regras_desc.get(r["regra"], r["regra"]),
             "severidade": regras_sev.get(r["regra"]), "na_fila": r["na_fila"], "em_analise": r["em_analise"],
             "desde": r["desde"], "motivo": MOTIVO_REVISAO.get(r["regra"])}
            for r in con.execute(
                f"""SELECT regra, SUM(status='novo') AS na_fila, SUM(status='em_analise') AS em_analise, MIN(primeiro_em) AS desde
                      FROM alerta WHERE status IN ('novo','em_analise') AND regra IN ({','.join('?' * len(revisao))})
                     GROUP BY regra ORDER BY COUNT(*) DESC""", revisao)
        ] if revisao else [],
        "lacunas": LACUNAS,
    }
    (destino / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    duck.close()
    con.close()
    return {"destino": str(destino), "alertas_publicados": len(alertas), "contagens": contagens}
