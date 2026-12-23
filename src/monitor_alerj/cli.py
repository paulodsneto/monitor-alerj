"""Linha de comando.

  monitor-alerj init                     cria o banco
  monitor-alerj fontes                   lista os coletores
  monitor-alerj coletar [-f NOME ...] [--desde AAAA-MM-DD] [--limite N]
  monitor-alerj regras                   roda as regras de cruzamento e gera alertas
  monitor-alerj relatorio                gera o relatório HTML do dia
  monitor-alerj exportar [--destino DIR]  gera a versão pública (Parquet/JSON) para o site
  monitor-alerj diario                   coletar + regras + relatorio (o que o agendador chama)
  monitor-alerj status                   últimas execuções por coletor
  monitor-alerj painel                   abre o Datasette sobre o banco (http://127.0.0.1:8001)
"""
from __future__ import annotations

import argparse
import os
import logging
import subprocess
import sys
from datetime import date

from . import config, db


def _args(argv=None):
    p = argparse.ArgumentParser(prog="monitor-alerj")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("fontes")
    c = sub.add_parser("coletar")
    c.add_argument("-f", "--fonte", action="append")
    c.add_argument("--desde", type=date.fromisoformat)
    c.add_argument("--limite", type=int)
    c.add_argument("--forcar", action="store_true", help="ignora o intervalo mínimo das fontes")
    sub.add_parser("regras")
    sub.add_parser("relatorio")
    e = sub.add_parser("exportar")
    e.add_argument("--destino")
    sub.add_parser("diario")
    sub.add_parser("status")
    sub.add_parser("painel")
    return p.parse_args(argv)


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    a = _args(argv)

    if a.cmd == "init":
        con = db.conectar()
        db.inicializar(con)
        print(f"banco pronto em {config.DB_PATH}")
        return 0

    if a.cmd == "fontes":
        from .coletores import REGISTRO
        for n, c in REGISTRO.items():
            dep = f" (depende de: {', '.join(c.depende_de)})" if c.depende_de else ""
            print(f"{n:28} {c.descricao}{dep}")
        return 0

    if a.cmd == "coletar":
        from .executor import executar
        r = executar(a.fonte, a.desde, a.limite, a.forcar)
        print(r)
        return 0 if all(v != "erro" for v in r.values()) else 2

    if a.cmd == "regras":
        from .regras import rodar_regras
        print(rodar_regras())
        return 0

    if a.cmd == "relatorio":
        from .relatorio import gerar
        print(gerar())
        return 0

    if a.cmd == "exportar":
        from .exportar import exportar
        print(exportar(a.destino))
        return 0

    if a.cmd == "diario":
        from .executor import executar
        from .regras import rodar_regras
        from .relatorio import gerar
        r = executar()
        print(r)
        print(rodar_regras())
        print(gerar())
        if os.environ.get("MONITOR_ALERJ_EXPORTAR"):
            from .exportar import exportar
            print(exportar(os.environ["MONITOR_ALERJ_EXPORTAR"]))
        return 0 if all(v != "erro" for v in r.values()) else 2

    if a.cmd == "status":
        con = db.conectar()
        db.inicializar(con)
        q = """SELECT coletor, MAX(inicio) inicio, status, registros, substr(coalesce(erro,''),1,120) erro
               FROM coleta_execucao GROUP BY coletor ORDER BY coletor"""
        for r in con.execute(q):
            print(f"{r['coletor']:28} {r['inicio']}  {r['status']:7} {r['registros']:>7}  {r['erro']}")
        return 0

    if a.cmd == "painel":
        meta = config.RAIZ / "deploy" / "datasette-metadata.json"
        cmd = [sys.executable, "-m", "datasette", str(config.DB_PATH), "--port", "8001", "--host", "127.0.0.1"]
        if meta.exists():
            cmd += ["--metadata", str(meta)]
        return subprocess.call(cmd)
    return 1


if __name__ == "__main__":
    sys.exit(main())
