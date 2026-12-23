"""Acesso ao SQLite: conexão, criação do esquema e upsert genérico."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib import resources
from typing import Iterable, Iterator, Mapping

from . import config


def agora() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def conectar(caminho=None) -> sqlite3.Connection:
    con = sqlite3.connect(caminho or config.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def inicializar(con: sqlite3.Connection) -> None:
    sql = resources.files("monitor_alerj").joinpath("schema.sql").read_text("utf-8")
    con.executescript(sql)
    _migrar(con)
    con.commit()


# Colunas acrescentadas depois da criação do banco: (tabela, coluna, tipo)
MIGRACOES = [("empresa", "natureza_juridica", "TEXT")]


def _migrar(con: sqlite3.Connection) -> None:
    for tabela, coluna, tipo in MIGRACOES:
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({tabela})")}
        if coluna not in cols:
            con.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")


@contextmanager
def transacao(con: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise


def upsert(con: sqlite3.Connection, tabela: str, linhas: Iterable[Mapping], chave: tuple[str, ...]) -> int:
    """INSERT ... ON CONFLICT DO UPDATE. Todas as linhas precisam ter as mesmas colunas."""
    linhas = list(linhas)
    if not linhas:
        return 0
    cols = list(linhas[0].keys())
    atualiza = [c for c in cols if c not in chave]
    sql = (
        f"INSERT INTO {tabela} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) "
        f"ON CONFLICT ({', '.join(chave)}) DO "
        + (f"UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in atualiza)}" if atualiza else "NOTHING")
    )
    con.executemany(sql, [tuple(l.get(c) for c in cols) for l in linhas])
    return len(linhas)


def ler_cursor(con: sqlite3.Connection, coletor: str) -> str | None:
    r = con.execute("SELECT valor FROM coleta_cursor WHERE coletor=?", (coletor,)).fetchone()
    return r["valor"] if r else None


def gravar_cursor(con: sqlite3.Connection, coletor: str, valor: str) -> None:
    con.execute(
        "INSERT INTO coleta_cursor (coletor, valor, atualizado) VALUES (?,?,?) "
        "ON CONFLICT(coletor) DO UPDATE SET valor=excluded.valor, atualizado=excluded.atualizado",
        (coletor, valor, agora()),
    )
