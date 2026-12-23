"""Orquestra a execução: ordena coletores por dependência, registra cada execução
e isola falhas (uma fonte fora do ar não impede as outras)."""
from __future__ import annotations

import logging
import traceback
from datetime import date, datetime, timedelta, timezone

from . import db
from .coletores import REGISTRO
from .coletores.base import Contexto
from .http import ClienteHTTP

log = logging.getLogger("monitor_alerj")


def ordenar(nomes: list[str]) -> list[str]:
    visitados: list[str] = []

    def visita(n: str, pilha=()):
        if n in visitados:
            return
        if n in pilha:
            raise ValueError(f"dependência circular em {n}")
        for d in REGISTRO[n].depende_de:
            visita(d, pilha + (n,))
        visitados.append(n)

    for n in nomes:
        visita(n)
    return visitados


def _em_dia(con, nome: str, horas: int) -> bool:
    r = con.execute("SELECT MAX(inicio) FROM coleta_execucao WHERE coletor=? AND status='ok'", (nome,)).fetchone()[0]
    if not r:
        return False
    ultima = datetime.fromisoformat(r)
    return datetime.now(timezone.utc) - ultima < timedelta(hours=horas)


def executar(nomes: list[str] | None = None, desde: date | None = None, limite: int | None = None,
             forcar: bool = False) -> dict[str, str]:
    """Sem `nomes` (execução diária), pula fontes coletadas há menos de `intervalo_horas`.
    Fontes pedidas explicitamente (`-f`) sempre rodam."""
    con = db.conectar()
    db.inicializar(con)
    explicitas = set(nomes or [])
    alvo = ordenar(nomes or list(REGISTRO))
    resultado: dict[str, str] = {}
    for nome in alvo:
        col = REGISTRO[nome]
        if not forcar and not desde and nome not in explicitas and _em_dia(con, nome, col.intervalo_horas):
            resultado[nome] = "em_dia"
            continue
        if any(resultado.get(d) == "erro" for d in col.depende_de):
            resultado[nome] = "pulado"
            log.warning("%s: pulado (dependência falhou)", nome)
            continue
        cur_antes = db.ler_cursor(con, nome)
        exec_id = con.execute(
            "INSERT INTO coleta_execucao (coletor, inicio, cursor_antes) VALUES (?,?,?)",
            (nome, db.agora(), cur_antes),
        ).lastrowid
        con.commit()
        http = ClienteHTTP(nome, con=con, verify=col.verify_tls)
        try:
            n = col.coletar(Contexto(con=con, http=http, desde=desde, limite=limite))
            status, erro = "ok", None
            log.info("%s: %s registros", nome, n)
        except Exception as e:  # isola a falha da fonte
            con.rollback()
            n, status, erro = 0, "erro", f"{e}\n{traceback.format_exc(limit=5)}"
            log.error("%s: erro: %s", nome, e)
        finally:
            http.close()
        con.execute(
            "UPDATE coleta_execucao SET fim=?, status=?, registros=?, cursor_depois=?, erro=? WHERE id=?",
            (db.agora(), status, n, db.ler_cursor(con, nome), erro, exec_id),
        )
        con.commit()
        resultado[nome] = status
    limpar_brutos(con)
    con.close()
    return resultado


def limpar_brutos(con) -> int:
    """Remove pastas diárias de data/raw mais antigas que RETENCAO_RAW_DIAS (0 = mantém tudo)."""
    import shutil
    from . import config
    if config.RETENCAO_RAW_DIAS <= 0:
        return 0
    corte = (date.today() - timedelta(days=config.RETENCAO_RAW_DIAS)).isoformat()
    removidas = 0
    for pasta in config.RAW_DIR.glob("*/*"):
        if pasta.is_dir() and pasta.name < corte and len(pasta.name) == 10:
            shutil.rmtree(pasta)
            removidas += 1
    con.execute("DELETE FROM arquivo_bruto WHERE substr(coletado_em,1,10) < ?", (corte,))
    con.commit()
    return removidas
