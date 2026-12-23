"""Valida o que o site executa: cada cruzamento e ficha do catálogo roda no DuckDB sobre os
Parquet exportados (mesmo dialeto do DuckDB-WASM). Requer `monitor-alerj exportar` antes."""
import json
import re
from pathlib import Path

import duckdb
import pytest

from monitor_alerj.exportar import CRUZAMENTOS, FICHAS, aplicar_macros

DADOS = Path(__file__).resolve().parents[1] / "site" / "dados"
pytestmark = pytest.mark.skipif(not (DADOS / "catalogo.json").exists(), reason="rode monitor-alerj exportar")


@pytest.fixture(scope="module")
def duck():
    con = duckdb.connect()
    cat = json.loads((DADOS / "catalogo.json").read_text(encoding="utf-8"))
    for ds in cat["datasets"]:
        con.execute(f"CREATE VIEW {ds['id']} AS SELECT * FROM read_parquet('{DADOS / (ds['id'] + '.parquet')}')")
    return con, cat


def test_macros():
    assert aplicar_macros("WHERE {{dep:x}}") == "WHERE TRUE"
    assert aplicar_macros("WHERE {{dep:x}}", {"dep": "310"}) == "WHERE x = '310'"
    assert aplicar_macros("WHERE {{dep:x}}", {"dep": "1' OR '1'='1"}) == "WHERE FALSE"
    assert aplicar_macros("{{cnpj:c}}", {"cnpj": "31.428.678/0001-01"}) == "c = '31428678000101'"
    assert aplicar_macros("{{ano:a}}", {"ano": "2026; DROP"}) == "TRUE"
    assert "''" in aplicar_macros("{{mun:m}}", {"mun": "D'Ávila"})


@pytest.mark.parametrize("cz", CRUZAMENTOS, ids=lambda c: c["id"])
def test_cruzamentos_rodam(duck, cz):
    con, cat = duck
    dep = cat["deputados"][0]["id"]
    for params in ({}, {"dep": dep, "ano": str(cat["anos"][0]), "mun": cat["municipios"][0]}):
        con.execute(f"SELECT * FROM ({aplicar_macros(cz['sql'], params)}) LIMIT 5").fetchall()


@pytest.mark.parametrize("tipo", list(FICHAS))
def test_fichas_rodam(duck, tipo):
    con, cat = duck
    valor = {"deputado": ("dep", cat["deputados"][0]["id"]), "cnpj": ("cnpj", "02539959000125"),
             "municipio": ("mun", cat["municipios"][0])}[tipo]
    for f in FICHAS[tipo]:
        con.execute(f"SELECT * FROM ({aplicar_macros(f['sql'], {valor[0]: valor[1]})}) LIMIT 5").fetchall()


def test_sem_pessoa_fisica_identificada(duck):
    """Nenhum documento que não seja CNPJ (14 dígitos) sai nas colunas de documento."""
    con, cat = duck
    for ds in cat["datasets"]:
        for tipo, col in ds["chaves"].items():
            if tipo != "cnpj":
                continue
            ruins = con.execute(
                f"SELECT COUNT(*) FROM {ds['id']} WHERE {col} IS NOT NULL AND NOT regexp_full_match({col}, '\\d{{14}}')"
            ).fetchone()[0]
            assert ruins == 0, f"{ds['id']}.{col} tem {ruins} documentos que não são CNPJ"


def test_alertas_publicos_sem_regra_de_revisao():
    from monitor_alerj.regras import PUBLICACAO
    alertas = json.loads((DADOS / "alertas.json").read_text(encoding="utf-8"))
    for a in alertas:
        assert PUBLICACAO[a["regra"]] == "automatica" or a["revisado"], a["id"]
        assert not re.search(r"\*{3}\d{6}\*{2}", json.dumps(a)), "CPF mascarado vazou no alerta"


def test_cruzar_bases_todas_combinacoes(duck):
    """Gera pelo próprio JS do site (node) o SQL de cada par de bases e executa no DuckDB."""
    import shutil
    import subprocess
    import time
    if not shutil.which("node"):
        pytest.skip("node não instalado")
    raiz = Path(__file__).resolve().parents[1]
    saida = subprocess.run(["node", str(raiz / "tests/js/gerar_sql_livre.mjs"), str(DADOS / "catalogo.json")],
                           capture_output=True, text=True, check=True).stdout
    con, _ = duck
    lentos = []
    for item in json.loads(saida):
        t0 = time.perf_counter()
        con.execute(f"SELECT * FROM ({item['sql']}) LIMIT 3").fetchall()
        if time.perf_counter() - t0 > 5:
            lentos.append(item["par"])
    assert not lentos, f"cruzamentos lentos (>5 s no desktop, piores no navegador): {lentos}"


def _faq():
    import html as htmllib
    pagina = (Path(__file__).resolve().parents[1] / "site" / "index.html").read_text(encoding="utf-8")
    sqls = [htmllib.unescape(m) for m in re.findall(r"<pre data-sql>(.*?)</pre>", pagina, re.S)]
    atalhos = re.findall(r'data-experimentar="([^"]+)"', pagina)
    return sqls, atalhos


def test_faq_exemplos_sql_rodam(duck):
    """Os exemplos ensinados na F.A.Q precisam funcionar (e respeitar a trava de só leitura do site)."""
    con, _ = duck
    sqls, _ = _faq()
    assert len(sqls) >= 3
    for sql in sqls:
        assert re.match(r"^(select|with)\b", sql.strip(), re.I) and ";" not in sql
        con.execute(f"SELECT * FROM ({sql}) LIMIT 3").fetchall()


def test_faq_atalhos_apontam_para_algo_que_existe(duck):
    _, cat = duck
    _, atalhos = _faq()
    bases = {d["id"]: d for d in cat["datasets"]}
    cruz = {c["id"] for c in cat["cruzamentos"]}
    for a in atalhos:
        aba, _, arg = a.partition(":")
        assert aba in {"ficha", "prontos", "livre", "sql"}, a
        if aba == "prontos":
            assert arg in cruz, a
        if aba == "livre":
            x, y, chave = arg.split(",")
            assert chave in bases[x]["chaves"] and chave in bases[y]["chaves"], a


def test_faq_explica_todas_as_regras():
    """Cada regra tem uma entrada na F.A.Q, com severidade e política de publicação iguais às do código."""
    from monitor_alerj.regras import PUBLICACAO, REGRAS
    pagina = (Path(__file__).resolve().parents[1] / "site" / "index.html").read_text(encoding="utf-8")
    na_faq = {m[0]: (m[1], m[2]) for m in re.findall(
        r'data-regra="([^"]+)" data-severidade="([^"]+)" data-publicacao="([^"]+)"', pagina)}
    assert set(na_faq) == {r.codigo for r in REGRAS}, "regra sem explicação na F.A.Q (ou explicação de regra inexistente)"
    for r in REGRAS:
        assert na_faq[r.codigo] == (r.severidade, PUBLICACAO[r.codigo]), r.codigo


def test_fila_de_revisao_publica_so_agregados():
    """O painel 'aguardando revisão' mostra regra, quantidade, data e motivo; nunca deputado nem detalhe."""
    from monitor_alerj.regras import MOTIVO_REVISAO, PUBLICACAO
    revisao = {k for k, v in PUBLICACAO.items() if v == "revisao"}
    assert set(MOTIVO_REVISAO) == revisao, "toda regra com revisão precisa de motivo explicado"
    meta = json.loads((DADOS / "meta.json").read_text(encoding="utf-8"))
    permitidas = {"regra", "descricao", "severidade", "na_fila", "em_analise", "desde", "motivo"}
    for r in meta["revisao_por_regra"]:
        assert set(r) == permitidas, f"campo inesperado na fila de revisão: {set(r) - permitidas}"
        assert r["regra"] in revisao and r["motivo"]
    assert sum(r["na_fila"] + r["em_analise"] for r in meta["revisao_por_regra"]) == meta["alertas_em_revisao"]


def test_toda_coluna_das_consultas_prontas_tem_rotulo(duck):
    """Colunas das bases, fichas e cruzamentos prontos precisam de rótulo em português no site."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node não instalado")
    con, cat = duck
    colunas = {c for ds in cat["datasets"] for c in ds["colunas"]}
    for q in [c["sql"] for c in CRUZAMENTOS] + [f["sql"] for fs in FICHAS.values() for f in fs]:
        colunas |= {d[0] for d in con.execute(f"SELECT * FROM ({aplicar_macros(q)}) LIMIT 0").description}
    raiz = Path(__file__).resolve().parents[1]
    js = "import { ROTULOS } from './site/util.js'; console.log(JSON.stringify(Object.keys(ROTULOS)));"
    rotulos = set(json.loads(subprocess.run(["node", "--input-type=module", "-e", js], cwd=raiz,
                                            capture_output=True, text=True, check=True).stdout))
    assert not (colunas - rotulos), f"colunas sem rótulo: {sorted(colunas - rotulos)}"
