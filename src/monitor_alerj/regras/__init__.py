"""Regras de cruzamento. Cada regra devolve INDÍCIOS para verificação humana, nunca conclusões.

Inspiração: Rosie (Operação Serenata de Amor) para "regra explicável + evidência + link",
e as tipologias de risco usadas por controle externo (empresa recém-aberta, sancionada,
inativa, vínculo entre doador/fornecedor de campanha e beneficiário de recurso público).

Cada alerta tem id determinístico (hash da regra + chave): rodar todo dia não duplica, só
atualiza `ultimo_em`. O status (novo, em_analise, descartado, confirmado) é do analista e
nunca é sobrescrito pelas regras.
"""
from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass

from .. import db



@dataclass
class Regra:
    codigo: str
    severidade: str           # info | atencao | alta
    descricao: str
    sql: str                  # cada linha: deputado_id, chave, titulo, detalhe, evidencia(JSON)


# Política de publicação no site público (exportar.py):
#  - "automatica": a regra só junta fatos objetivos de documentos oficiais sobre o deputado e
#    pessoas jurídicas; o alerta vai para o site assim que gerado;
#  - "revisao": a regra depende de casamento por nome de pessoa física (risco de homônimo) ou
#    expõe pessoa física; só vai para o site com status 'confirmado' dado por um analista.
PUBLICACAO = {
    "emenda_beneficiario_sancionado": "automatica",
    "emenda_beneficiario_inativo": "automatica",
    "emenda_beneficiario_recem_aberto": "automatica",
    "fornecedor_campanha_beneficiario_emenda": "automatica",
    "fornecedor_campanha_contratado_poder_publico": "automatica",
    "concentracao_emendas_beneficiario": "automatica",
    "beneficiarios_mesmo_endereco": "automatica",
    "faltas_mes": "automatica",
    "doador_socio_beneficiario_emenda": "revisao",
    "assessor_socio_beneficiario_emenda": "revisao",
    "assessor_fornecedor_campanha": "revisao",
}

# Por que a regra exige revisão humana antes de publicar (mostrado no site, sem expor o caso).
MOTIVO_REVISAO = {
    "doador_socio_beneficiario_emenda": "Compara nome e os seis dígitos visíveis do CPF de doadores com sócios de empresas. Pessoas diferentes podem coincidir; alguém precisa confirmar que é a mesma pessoa.",
    "assessor_socio_beneficiario_emenda": "Compara só o nome do servidor do gabinete com o nome do sócio, sem documento. Homônimos são comuns; alguém precisa confirmar que é a mesma pessoa.",
    "assessor_fornecedor_campanha": "Compara só o nome do servidor do gabinete com fornecedores da campanha, sem documento. Além do risco de homônimo, trabalhar na campanha e depois no gabinete é permitido; a revisão separa o que merece atenção.",
}

# Onde o cidadão confere cada alerta (aparece no site junto do alerta).
COMO_VERIFICAR = {
    "emenda_beneficiario_sancionado": "Consulte o CNPJ no CEIS/CNEP do Portal da Transparência (CGU) e a emenda no painel de emendas da ALERJ (CGPOF).",
    "emenda_beneficiario_inativo": "Consulte a situação cadastral do CNPJ na Receita Federal e a emenda no painel da ALERJ (CGPOF).",
    "emenda_beneficiario_recem_aberto": "Compare a data de abertura do CNPJ (Receita Federal) com o exercício da emenda (CGPOF).",
    "fornecedor_campanha_beneficiario_emenda": "Confira a despesa de campanha no DivulgaCandContas (TSE) e o beneficiário da emenda no CGPOF.",
    "fornecedor_campanha_contratado_poder_publico": "Confira a despesa de campanha no DivulgaCandContas (TSE) e o contrato no portal de dados do TCE-RJ (processo indicado).",
    "concentracao_emendas_beneficiario": "Some as emendas do deputado no ano no painel de emendas da ALERJ (CGPOF).",
    "beneficiarios_mesmo_endereco": "Compare o endereço dos CNPJs na Receita Federal.",
    "faltas_mes": "Veja o relatório mensal de presenças no site da ALERJ (Ordem do Dia > Presenças).",
    "doador_socio_beneficiario_emenda": "Compare o quadro societário (Receita Federal) com as doações no DivulgaCandContas (TSE).",
    "assessor_socio_beneficiario_emenda": "Compare a lista de servidores do gabinete (Res. 178/2019) com o quadro societário do beneficiário. Atenção a homônimos.",
    "assessor_fornecedor_campanha": "Compare a lista de servidores do gabinete (Res. 178/2019) com as despesas de campanha no TSE. Atenção a homônimos.",
}


REGRAS: list[Regra] = [
    Regra("emenda_beneficiario_sancionado", "alta",
          "Beneficiário de emenda com sanção vigente no CEIS/CNEP (CGU)",
          """SELECT e.deputado_id, e.id || '|' || s.id AS chave,
                    'Emenda ' || e.id || ' para entidade sancionada (' || s.cadastro || ')' AS titulo,
                    e.beneficiario_nome || ' (' || e.beneficiario_doc || '), ' || brl(e.valor_previsto)
                      || '. Sanção: ' || coalesce(s.orgao,'') || ', ' || coalesce(s.inicio,'') || ' a ' || coalesce(s.fim,'') AS detalhe,
                    json_object('emenda', e.id, 'cnpj', e.beneficiario_doc, 'sancao', s.id, 'cadastro', s.cadastro,
                                'fundamento', s.fundamento, 'url_emenda', e.url_origem) AS evidencia
             FROM emenda e JOIN sancao s ON s.doc = e.beneficiario_doc
             WHERE s.fim IS NULL OR s.fim = '' OR substr(s.fim,7,4)||'-'||substr(s.fim,4,2)||'-'||substr(s.fim,1,2) >= date('now')"""),

    Regra("emenda_beneficiario_inativo", "alta",
          "Beneficiário de emenda com CNPJ não ativo na Receita",
          """SELECT e.deputado_id, e.id AS chave,
                    'Emenda ' || e.id || ' para CNPJ ' || coalesce(emp.situacao,'?') AS titulo,
                    e.beneficiario_nome || ' (' || e.beneficiario_doc || '), ' || brl(e.valor_previsto) AS detalhe,
                    json_object('emenda', e.id, 'cnpj', e.beneficiario_doc, 'situacao', emp.situacao) AS evidencia
             FROM emenda e JOIN empresa emp ON emp.cnpj = e.beneficiario_doc
             WHERE emp.situacao IS NOT NULL AND upper(emp.situacao) <> 'ATIVA'"""),

    Regra("emenda_beneficiario_recem_aberto", "atencao",
          "Beneficiário de emenda aberto menos de 1 ano antes do exercício da emenda",
          """SELECT e.deputado_id, e.id AS chave,
                    'Emenda ' || e.id || ' para entidade aberta em ' || emp.data_abertura AS titulo,
                    e.beneficiario_nome || ' (' || e.beneficiario_doc || '), exercício ' || e.ano || ', ' || brl(e.valor_previsto) AS detalhe,
                    json_object('emenda', e.id, 'cnpj', e.beneficiario_doc, 'abertura', emp.data_abertura) AS evidencia
             FROM emenda e JOIN empresa emp ON emp.cnpj = e.beneficiario_doc
             WHERE emp.data_abertura >= date((e.ano - 1) || '-01-01')
               AND coalesce(emp.natureza_juridica, '') NOT LIKE '1%'   -- ente público (fundo, secretaria) não conta"""),

    Regra("fornecedor_campanha_beneficiario_emenda", "alta",
          "Fornecedor da campanha do deputado é beneficiário de emenda do mesmo deputado",
          """SELECT e.deputado_id, e.id || '|' || d.fornecedor_doc AS chave,
                    'Fornecedor de campanha ' || d.ano_eleicao || ' recebe emenda ' || e.id AS titulo,
                    coalesce(d.fornecedor_nome, e.beneficiario_nome) || ' (' || d.fornecedor_doc || '): R$ '
                      || brl(SUM(d.valor)) || ' na campanha; emenda de ' || brl(e.valor_previsto) AS detalhe,
                    json_object('emenda', e.id, 'cnpj', d.fornecedor_doc, 'ano_eleicao', d.ano_eleicao,
                                'valor_campanha', SUM(d.valor)) AS evidencia
             FROM emenda e JOIN campanha_despesa d
               ON d.fornecedor_doc = e.beneficiario_doc AND d.deputado_id = e.deputado_id
             GROUP BY e.id, d.fornecedor_doc, d.ano_eleicao"""),

    Regra("doador_socio_beneficiario_emenda", "alta",
          "Doador da campanha é sócio de entidade beneficiária de emenda do mesmo deputado",
          """SELECT e.deputado_id, e.id || '|' || so.nome AS chave,
                    'Doador de campanha é sócio de beneficiário da emenda ' || e.id AS titulo,
                    so.nome || ' (' || so.qualificacao || ' de ' || e.beneficiario_nome || ') doou R$ '
                      || brl(SUM(r.valor)) || ' em ' || r.ano_eleicao AS detalhe,
                    json_object('emenda', e.id, 'cnpj', e.beneficiario_doc, 'socio', so.nome,
                                'doc_mascarado', so.doc_mascarado, 'valor_doado', SUM(r.valor)) AS evidencia
             FROM emenda e
             JOIN empresa_socio so ON so.cnpj = e.beneficiario_doc
             JOIN campanha_receita r ON r.deputado_id = e.deputado_id
              AND r.doador_doc = so.doc_mascarado AND upper(r.doador_nome) = upper(so.nome)
             GROUP BY e.id, so.nome, r.ano_eleicao"""),

    Regra("assessor_socio_beneficiario_emenda", "atencao",
          "Servidor do gabinete tem o mesmo nome de sócio de beneficiário de emenda do deputado (checar homônimo)",
          """SELECT e.deputado_id, e.id || '|' || sg.nome AS chave,
                    'Servidor do gabinete com nome de sócio do beneficiário da emenda ' || e.id AS titulo,
                    sg.nome || ' (' || coalesce(sg.cargo,'') || ') x sócio de ' || e.beneficiario_nome AS detalhe,
                    json_object('emenda', e.id, 'cnpj', e.beneficiario_doc, 'servidor', sg.nome, 'cargo', sg.cargo) AS evidencia
             FROM emenda e
             JOIN empresa_socio so ON so.cnpj = e.beneficiario_doc
             JOIN servidor_gabinete sg ON sg.deputado_id = e.deputado_id AND upper(sg.nome) = upper(so.nome)"""),

    Regra("assessor_fornecedor_campanha", "info",
          "Servidor do gabinete foi fornecedor (pessoa física) ou é sócio de fornecedor da campanha do deputado",
          """SELECT d.deputado_id, sg.nome || '|' || d.fornecedor_doc AS chave,
                    'Servidor do gabinete ligado a fornecedor de campanha ' || d.ano_eleicao AS titulo,
                    sg.nome || ' x ' || coalesce(d.fornecedor_nome,'') || ': ' || brl(SUM(d.valor)) AS detalhe,
                    json_object('servidor', sg.nome, 'fornecedor', d.fornecedor_nome, 'doc', d.fornecedor_doc,
                                'valor', SUM(d.valor)) AS evidencia
             FROM campanha_despesa d
             JOIN servidor_gabinete sg ON sg.deputado_id = d.deputado_id
             LEFT JOIN empresa_socio so ON so.cnpj = d.fornecedor_doc AND upper(so.nome) = upper(sg.nome)
             WHERE upper(d.fornecedor_nome) = upper(sg.nome) OR so.nome IS NOT NULL
             GROUP BY sg.nome, d.fornecedor_doc, d.ano_eleicao"""),

    Regra("fornecedor_campanha_contratado_poder_publico", "atencao",
          "Fornecedor exclusivo da campanha (até 2 candidatos) contratado por Estado/município após a eleição, contrato >= R$ 10 mil",
          """WITH exclusivo AS (
                 SELECT fornecedor_doc FROM campanha_despesa
                 WHERE length(fornecedor_doc) = 14 GROUP BY fornecedor_doc
                 HAVING COUNT(DISTINCT tse_sq_candidato) <= 2)
             SELECT d.deputado_id, d.deputado_id || '|' || d.fornecedor_doc AS chave,
                    'Fornecedor da campanha ' || d.ano_eleicao || ' tem ' || COUNT(DISTINCT c.id) || ' contrato(s) público(s) depois da eleição' AS titulo,
                    coalesce(max(c.fornecedor_nome), d.fornecedor_nome) || ' (' || d.fornecedor_doc || '): ' || COUNT(DISTINCT c.id)
                      || ' contrato(s), total ' || brl(SUM(c.valor)) || ', entre ' || substr(MIN(c.data_assinatura),1,10) || ' e '
                      || substr(MAX(c.data_assinatura),1,10) || '. Contratantes: '
                      || CASE WHEN length(group_concat(DISTINCT coalesce(c.orgao_nome, c.municipio))) > 220
                              THEN substr(group_concat(DISTINCT coalesce(c.orgao_nome, c.municipio)), 1, 220) || '…'
                              ELSE group_concat(DISTINCT coalesce(c.orgao_nome, c.municipio)) END AS detalhe,
                    json_object('cnpj', d.fornecedor_doc, 'ano_eleicao', d.ano_eleicao, 'contratos', COUNT(DISTINCT c.id),
                                'valor', SUM(c.valor), 'primeiro_contrato', substr(MIN(c.data_assinatura),1,10),
                                'processos', group_concat(DISTINCT c.url)) AS evidencia
             FROM (SELECT DISTINCT deputado_id, fornecedor_doc, fornecedor_nome, ano_eleicao FROM campanha_despesa
                   WHERE deputado_id IS NOT NULL AND fornecedor_doc IN (SELECT fornecedor_doc FROM exclusivo)) d
             JOIN contratacao c ON c.fornecedor_doc = d.fornecedor_doc
             WHERE c.valor >= 10000
               AND c.data_assinatura >= CASE d.ano_eleicao WHEN 2022 THEN '2022-10-02' ELSE '2026-10-04' END
             GROUP BY d.deputado_id, d.fornecedor_doc, d.ano_eleicao"""),

    Regra("concentracao_emendas_beneficiario", "info",
          "Mais de 30% do valor de emendas do deputado no ano vai para um único CNPJ",
          """WITH t AS (SELECT deputado_id, ano, SUM(valor_previsto) tot FROM emenda WHERE deputado_id IS NOT NULL GROUP BY 1,2),
                  b AS (SELECT e.deputado_id, e.ano, e.beneficiario_doc, max(e.beneficiario_nome) nome, SUM(e.valor_previsto) v, COUNT(*) n
                        FROM emenda e LEFT JOIN empresa emp ON emp.cnpj = e.beneficiario_doc
                        WHERE e.beneficiario_doc IS NOT NULL AND e.deputado_id IS NOT NULL
                          AND coalesce(emp.natureza_juridica, '') NOT LIKE '1%'   -- só entidades privadas/OSC
                        GROUP BY 1,2,3)
             SELECT b.deputado_id, b.ano || '|' || b.beneficiario_doc AS chave,
                    printf('%.0f%%', 100.0*b.v/t.tot) || ' das emendas de ' || b.ano || ' para um só beneficiário' AS titulo,
                    b.nome || ' (' || b.beneficiario_doc || '): ' || b.n || ' emenda(s), ' || brl(b.v)
                      || ' de ' || brl(t.tot) AS detalhe,
                    json_object('ano', b.ano, 'cnpj', b.beneficiario_doc, 'valor', b.v, 'total', t.tot) AS evidencia
             FROM b JOIN t USING (deputado_id, ano)
             WHERE t.tot > 0 AND b.v / t.tot > 0.30"""),

    Regra("beneficiarios_mesmo_endereco", "atencao",
          "Beneficiários de emendas diferentes com o mesmo endereço na Receita",
          """WITH x AS (SELECT DISTINCT e.beneficiario_doc cnpj, upper(trim(emp.logradouro)) ender, emp.municipio
                        FROM emenda e JOIN empresa emp ON emp.cnpj = e.beneficiario_doc
                        WHERE length(trim(emp.logradouro)) > 10),
                  g AS (SELECT ender, municipio, group_concat(cnpj) cnpjs, COUNT(*) n FROM x GROUP BY 1,2 HAVING n > 1)
             SELECT (SELECT e.deputado_id FROM emenda e WHERE instr(g.cnpjs, e.beneficiario_doc) > 0 LIMIT 1) AS deputado_id,
                    g.ender || '|' || g.municipio AS chave,
                    g.n || ' beneficiários de emenda no mesmo endereço' AS titulo,
                    g.ender || ', ' || coalesce(g.municipio,'') || ': ' || g.cnpjs AS detalhe,
                    json_object('endereco', g.ender, 'municipio', g.municipio, 'cnpjs', g.cnpjs) AS evidencia
             FROM g"""),

    Regra("faltas_mes", "info",
          "Deputado com 4 ou mais faltas em sessões deliberativas no mês",
          """SELECT f.deputado_id, f.competencia AS chave,
                    f.faltas || ' faltas em ' || f.competencia AS titulo,
                    'Dias: ' || coalesce(f.dias,'-') || '. Publicado em ' || coalesce(f.publicado_em,'?') AS detalhe,
                    json_object('competencia', f.competencia, 'faltas', f.faltas, 'url', f.url) AS evidencia
             FROM falta_mensal f WHERE f.faltas >= 4 AND f.deputado_id IS NOT NULL"""),
]


def _brl(v) -> str:
    """1234567.8 -> 'R$ 1.234.567,80' (função SQL usada nos textos dos alertas)."""
    if v is None:
        return "R$ -"
    return "R$ " + f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _id(regra: str, chave: str) -> str:
    return hashlib.sha1(f"{regra}|{chave}".encode()).hexdigest()[:20]


def rodar_regras(con: sqlite3.Connection | None = None) -> dict[str, int]:
    proprio = con is None
    con = con or db.conectar()
    db.inicializar(con)
    con.create_function("brl", 1, _brl, deterministic=True)
    agora, resumo = db.agora(), {}
    for r in REGRAS:
        try:
            linhas = con.execute(r.sql).fetchall()
        except sqlite3.Error as e:
            resumo[r.codigo] = f"erro: {e}"
            continue
        for l in linhas:
            con.execute(
                """INSERT INTO alerta (id, regra, severidade, deputado_id, titulo, detalhe, evidencia, primeiro_em, ultimo_em)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET titulo=excluded.titulo, detalhe=excluded.detalhe,
                     evidencia=excluded.evidencia, severidade=excluded.severidade, ultimo_em=excluded.ultimo_em""",
                (_id(r.codigo, l["chave"]), r.codigo, r.severidade, l["deputado_id"], l["titulo"],
                 l["detalhe"], l["evidencia"], agora, agora),
            )
        # alerta não analisado que a regra deixou de produzir (dado corrigido na fonte, regra
        # refinada) sai de cena como 'obsoleto'; os já analisados ficam como o analista deixou
        con.execute("UPDATE alerta SET status='obsoleto' WHERE regra=? AND status='novo' AND ultimo_em < ?",
                    (r.codigo, agora))
        resumo[r.codigo] = len(linhas)
    con.commit()
    if proprio:
        con.close()
    return resumo
