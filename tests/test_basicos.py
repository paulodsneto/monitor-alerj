import sqlite3

from monitor_alerj import db
from monitor_alerj.coletores.base import so_digitos, valor_br
from monitor_alerj.coletores.emendas_redeplan import _periodo
from monitor_alerj.coletores.tse import mascarar_doc
from monitor_alerj.nomes import Resolvedor, normalizar


def test_valor_br():
    assert valor_br(" R$ 1.234,56 ") == 1234.56
    assert valor_br("950367") == 950367.0
    assert valor_br("") is None
    assert valor_br(10) == 10.0


def test_so_digitos():
    assert so_digitos("31.428.678/0001-01") == "31428678000101"
    assert so_digitos(None) is None


def test_mascara_cpf_igual_receita():
    # CPF fictício: a máscara precisa bater com o formato do QSA (***nnnnnn**)
    assert mascarar_doc("123.456.789-09") == "***456789**"
    assert mascarar_doc("31428678000101") == "31428678000101"


def test_normalizar():
    assert normalizar("Prof. Josemar", tirar_titulos=True) == "JOSEMAR"
    assert normalizar("ÍNDIA  ARMELAU") == "INDIA ARMELAU"


def test_periodo_relatorio():
    assert _periodo("5º bimestre 2026 Relatório.csv") == 5
    assert _periodo("4bi_Relatório 2026.csv") == 4
    assert _periodo("relatorio_..._2_bimestre_2026.csv") == 2
    assert _periodo("2quadri_2025_Relatório.csv") == 2


def _banco():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    db.inicializar(con)
    for i, n in [("1", "FILIPPE POUBEL"), ("2", "BRAZÃO"), ("3", "PROFESSOR JOSEMAR"), ("4", "LUIZ PAULO")]:
        con.execute("INSERT INTO deputado (id, nome, fonte, coletado_em) VALUES (?,?,'t','t')", (i, n))
    return con


def test_resolvedor_variacoes():
    r = Resolvedor(_banco())
    assert r.resolver("POUBEL") == "1"
    assert r.resolver("Pedro Brazão") == "2"
    assert r.resolver("Prof. Josemar") == "3"
    assert r.resolver("Fulano Inexistente") is None


def test_resolvedor_lista_e_institucional():
    con = _banco()
    r = Resolvedor(con)
    assert [d for _, d in r.resolver_lista("Luiz Paulo E Poubel.")] == ["4", "1"]
    assert r.resolver("Poder Executivo") is None
    assert con.execute("SELECT COUNT(*) FROM nome_nao_resolvido WHERE nome='Poder Executivo'").fetchone()[0] == 0
