"""Relatório diário em HTML estático (data/relatorios/AAAA-MM-DD.html e index.html).

Um arquivo só, sem dependência externa: abre no navegador do Windows direto pelo
\\\\wsl$\\... ou pelo `monitor-alerj painel`. O detalhe e a exploração ficam no Datasette.
"""
from __future__ import annotations

import json
import shutil
from datetime import date

from jinja2 import Environment, PackageLoader, select_autoescape

from .. import config, db


def _q(con, sql, *args):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def gerar() -> str:
    con = db.conectar()
    db.inicializar(con)
    hoje = date.today().isoformat()
    ctx = {
        "hoje": hoje,
        "gerado_em": db.agora(),
        "coletas": _q(con, """
            SELECT e.coletor, e.inicio, e.fim, e.status, e.registros, substr(coalesce(e.erro,''),1,200) erro
            FROM coleta_execucao e JOIN (SELECT coletor, MAX(id) id FROM coleta_execucao GROUP BY coletor) u USING (id)
            ORDER BY e.status <> 'erro', e.coletor"""),
        "alertas_novos": _q(con, """
            SELECT a.*, d.nome deputado, d.partido FROM alerta a LEFT JOIN deputado d ON d.id = a.deputado_id
            WHERE a.primeiro_em >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-1 day') AND a.status NOT IN ('descartado','obsoleto')
            ORDER BY CASE a.severidade WHEN 'alta' THEN 0 WHEN 'atencao' THEN 1 ELSE 2 END, a.regra"""),
        "alertas_por_regra": _q(con, """
            SELECT regra, severidade, COUNT(*) n, SUM(status='novo') novos FROM alerta
            WHERE status NOT IN ('descartado','obsoleto') GROUP BY 1,2
            ORDER BY CASE severidade WHEN 'alta' THEN 0 WHEN 'atencao' THEN 1 ELSE 2 END, n DESC"""),
        "deputados": _q(con, """
            SELECT d.id, d.nome, d.partido, d.situacao,
              (SELECT COUNT(*) FROM emenda e WHERE e.deputado_id=d.id AND e.ano=strftime('%Y','now')) emendas_ano,
              (SELECT SUM(valor_previsto) FROM emenda e WHERE e.deputado_id=d.id AND e.ano=strftime('%Y','now')) valor_ano,
              (SELECT SUM(valor_pago) FROM emenda e WHERE e.deputado_id=d.id AND e.ano=strftime('%Y','now')) pago_ano,
              (SELECT COUNT(DISTINCT p.id) FROM proposicao_autor pa JOIN proposicao p ON p.id=pa.proposicao_id
                 WHERE pa.deputado_id=d.id AND p.tipo IN ('PL','PLC','PEC')) projetos,
              (SELECT COUNT(DISTINCT p.id) FROM proposicao_autor pa JOIN proposicao p ON p.id=pa.proposicao_id
                 WHERE pa.deputado_id=d.id AND p.tipo IN ('LEI','LC')) leis,
              (SELECT COUNT(DISTINCT p.id) FROM proposicao_autor pa JOIN proposicao p ON p.id=pa.proposicao_id
                 WHERE pa.deputado_id=d.id AND p.tipo='REQINF') req_info,
              (SELECT SUM(faltas) FROM falta_mensal f WHERE f.deputado_id=d.id AND f.competencia >= strftime('%Y-01','now')) faltas_ano,
              (SELECT COUNT(*) FROM servidor_gabinete s WHERE s.deputado_id=d.id) servidores,
              (SELECT COUNT(*) FROM alerta a WHERE a.deputado_id=d.id AND a.severidade='alta' AND a.status NOT IN ('descartado','obsoleto')) alertas_alta,
              (SELECT COUNT(*) FROM alerta a WHERE a.deputado_id=d.id AND a.severidade='atencao' AND a.status NOT IN ('descartado','obsoleto')) alertas_atencao
            FROM deputado d WHERE d.situacao='exercicio' ORDER BY alertas_alta DESC, alertas_atencao DESC, d.nome"""),
        "pauta": _q(con, """
            SELECT p.*, d.nome deputado FROM pauta_item p LEFT JOIN deputado d ON d.id=p.deputado_id
            WHERE p.data >= ? ORDER BY p.data, p.sessao, p.ordem LIMIT 60""", hoje),
        "emendas_mov": _q(con, """
            SELECT e.id, e.ano, d.nome deputado, e.beneficiario_nome, e.municipio, e.valor_previsto, e.valor_empenhado, e.valor_pago
            FROM emenda e LEFT JOIN deputado d ON d.id=e.deputado_id
            WHERE e.coletado_em >= date('now','-1 day') AND e.valor_pago > 0
            ORDER BY e.valor_pago DESC LIMIT 25"""),
        "nao_resolvidos": _q(con, "SELECT nome, contexto, ocorrencias FROM nome_nao_resolvido ORDER BY ocorrencias DESC LIMIT 20"),
        "lacunas": LACUNAS,
    }
    env = Environment(loader=PackageLoader("monitor_alerj", "relatorio/templates"), autoescape=select_autoescape())
    env.filters["brl"] = lambda v: "-" if v in (None, "") else f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    env.filters["json"] = lambda v: json.loads(v) if v else {}
    html = env.get_template("diario.html").render(**ctx)
    destino = config.RELATORIOS_DIR / f"{hoje}.html"
    destino.write_text(html, encoding="utf-8")
    shutil.copyfile(destino, config.RELATORIOS_DIR / "index.html")
    con.close()
    return str(destino)


LACUNAS = [
    "Voto nominal por deputado: a ALERJ não publica (só o placar na nota taquigráfica). Caminho: pedido via LAI.",
    "Verba de gabinete (DOCIGP): exige navegador headless (Playwright); ainda não coletada.",
    "PNCP: o portal recusou conexões desta rede durante o levantamento; contratos vêm do TCE-RJ.",
    "Presença: a ALERJ publica faltas mensais, não presença por sessão.",
    "Capital (município do Rio) não está no SIGFIS do TCE-RJ: contratos municipais da capital ficam de fora.",
]
