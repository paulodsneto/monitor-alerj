"""Contrato dos coletores.

Cada coletor:
- tem um `nome` único (usado no cursor, no arquivo bruto e no log de execução);
- declara `depende_de` (coletores que precisam rodar antes, ex.: deputados);
- implementa `coletar(ctx)` e devolve o número de registros gravados;
- é idempotente: rodar duas vezes no mesmo dia não duplica nada (upsert por chave natural);
- é incremental quando a fonte permite, lendo/gravando o cursor e reprocessando
  `config.SOBREPOSICAO_DIAS` para pegar correções retroativas da fonte.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta

from .. import config, db
from ..http import ClienteHTTP


@dataclass
class Contexto:
    con: sqlite3.Connection
    http: ClienteHTTP
    desde: date | None = None          # força uma janela (reprocessamento)
    ate: date = field(default_factory=date.today)
    limite: int | None = None          # útil para teste: para após N itens


class Coletor:
    nome: str = ""
    descricao: str = ""
    depende_de: tuple[str, ...] = ()
    verify_tls: bool = True
    # Intervalo mínimo entre coletas bem-sucedidas na execução diária (custo e respeito à fonte).
    # O ritmo real de mudança de cada fonte define o valor; `coletar -f` ou --forcar ignoram.
    intervalo_horas: int = 20

    def coletar(self, ctx: Contexto) -> int:  # pragma: no cover - interface
        raise NotImplementedError

    # Utilitários comuns ---------------------------------------------------
    def janela(self, ctx: Contexto) -> tuple[date, date]:
        """Início da coleta: --desde explícito > cursor - sobreposição > carga inicial."""
        if ctx.desde:
            return ctx.desde, ctx.ate
        cur = db.ler_cursor(ctx.con, self.nome)
        if cur:
            return date.fromisoformat(cur[:10]) - timedelta(days=config.SOBREPOSICAO_DIAS), ctx.ate
        return ctx.ate - timedelta(days=config.CARGA_INICIAL_DIAS), ctx.ate

    @staticmethod
    def id_hash(*partes) -> str:
        bruto = json.dumps(partes, ensure_ascii=False, default=str, sort_keys=True)
        return hashlib.sha1(bruto.encode("utf-8")).hexdigest()[:20]


def so_digitos(v: str | None) -> str | None:
    if not v:
        return None
    d = "".join(c for c in v if c.isdigit())
    return d or None


def valor_br(v) -> float | None:
    """'1.234,56' -> 1234.56 ; aceita número já convertido."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace("R$", "").replace("\xa0", "").strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None
