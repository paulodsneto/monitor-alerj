"""Resolução de nome -> deputado_id.

Cada sistema tem seu próprio id (site da ALERJ, CGPOF, DOCIGP, Domino só tem nome, TSE tem
SQ_CANDIDATO). A chave canônica é o id do site da ALERJ; os demais casam por nome normalizado.
Ordem: de-para manual (deploy/apelidos.csv) > nome normalizado exato > similaridade alta.
O que não casa vai para `nome_nao_resolvido`, para revisão humana; nunca se chuta abaixo do limiar.
"""
from __future__ import annotations

import csv
import difflib
import re
import sqlite3
import unicodedata
from functools import lru_cache

from . import config, db

TITULOS = r"\b(PROF|PROFA|PROFESSOR|PROFESSORA|DR|DRA|DOUTOR|DOUTORA|DEP|DEPUTADO|DEPUTADA|DEL|DELEGADO|DELEGADA|PASTOR|PASTORA|CORONEL|CEL|SARGENTO|SGT|CAPITAO|CABO|SUBTENENTE|COMANDANTE|BISPO|IRMAO|IRMA|VEREADOR)\b\.?"
LIMIAR = 0.88
# Autores institucionais: não são deputados e não devem ir para a fila de revisão.
INSTITUCIONAL = re.compile(r"PODER|MINIST|COMISS|DEFENSORIA|TRIBUNAL|MESA DIRETORA|GOVERNADOR|PROCURADORIA|^\d+$|^CPI\b", re.I)


def normalizar(nome: str | None, tirar_titulos: bool = False) -> str:
    if not nome:
        return ""
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[^A-Z ]", " ", s)
    if tirar_titulos:
        s = re.sub(TITULOS, " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _apelidos() -> dict[str, str]:
    arq = config.RAIZ / "deploy" / "apelidos.csv"
    if not arq.exists():
        return {}
    with arq.open(encoding="utf-8") as f:
        return {normalizar(r["nome_fonte"]): r["deputado_id"] for r in csv.DictReader(f) if r.get("deputado_id")}


class Resolvedor:
    def __init__(self, con: sqlite3.Connection):
        self.con = con
        self.manual = _apelidos()
        self.idx: dict[str, str] = {}
        for r in con.execute("SELECT id, nome, nome_civil FROM deputado"):
            for n in (r["nome"], r["nome_civil"]):
                if n:
                    self.idx.setdefault(normalizar(n), r["id"])
                    self.idx.setdefault(normalizar(n, True), r["id"])
        self.chaves = list(self.idx)

    @lru_cache(maxsize=4096)
    def resolver(self, nome: str | None, contexto: str = "") -> str | None:
        if not nome:
            return None
        n = normalizar(nome)
        if n in self.manual:
            return self.manual[n]
        for k in (n, normalizar(nome, True)):
            if k in self.idx:
                return self.idx[k]
        k = normalizar(nome, True)
        melhor = difflib.get_close_matches(k, self.chaves, n=2, cutoff=LIMIAR)
        # só aceita se não houver empate ambíguo entre dois deputados diferentes
        if melhor and (len(melhor) == 1 or self.idx[melhor[0]] == self.idx[melhor[1]]):
            return self.idx[melhor[0]]
        dep = self._por_tokens(k)
        if dep:
            return dep
        dep = self._de_candidatura(nome)
        if dep:
            return dep
        if INSTITUCIONAL.search(nome.strip()):
            return None
        self.con.execute(
            "INSERT INTO nome_nao_resolvido (nome, contexto, visto_em) VALUES (?,?,?) "
            "ON CONFLICT(nome) DO UPDATE SET visto_em=excluded.visto_em, ocorrencias=ocorrencias+1",
            (nome.strip(), contexto, db.agora()),
        )
        return None

    def _por_tokens(self, k: str) -> str | None:
        """Um nome contido no outro, palavra a palavra ("POUBEL" x "FILIPPE POUBEL",
        "PEDRO BRAZAO" x "BRAZAO"). Só aceita se apontar para um único deputado."""
        tk = {t for t in k.split() if len(t) >= 4}
        if not tk:
            return None
        ids = set()
        for chave, dep in self.idx.items():
            tc = {t for t in chave.split() if len(t) >= 4}
            if tc and (tk <= tc or tc <= tk):
                ids.add(dep)
        return ids.pop() if len(ids) == 1 else None

    def _de_candidatura(self, nome: str) -> str | None:
        """Ex-deputado ou suplente que exerceu mandato não está na lista atual do site.
        Se o nome casar com uma candidatura de 2022 a deputado estadual (eleito ou suplente),
        cria o deputado com id 'tse-<SQ>' e situacao 'fora_da_lista'."""
        alvo = {normalizar(nome), normalizar(nome, True)}
        achados = {}
        for r in self.con.execute(
            "SELECT sq_candidato, nome, nome_urna, partido FROM candidato WHERE ano_eleicao=2022 "
            "AND (situacao_turno LIKE 'ELEITO%' OR situacao_turno LIKE 'SUPLENTE%')"):
            chaves = {normalizar(r["nome_urna"]), normalizar(r["nome_urna"], True), normalizar(r["nome"])}
            if alvo & chaves:
                achados[r["sq_candidato"]] = r
        if len(achados) != 1:
            return None
        r = next(iter(achados.values()))
        dep_id = f"tse-{r['sq_candidato']}"
        self.con.execute(
            "INSERT OR IGNORE INTO deputado (id, nome, nome_civil, partido, situacao, legislatura, tse_sq_candidato, fonte, coletado_em) "
            "VALUES (?,?,?,?, 'fora_da_lista', '13ª Legislatura (2023 – 2027)', ?, 'tse', ?)",
            (dep_id, r["nome_urna"], r["nome"], r["partido"], r["sq_candidato"], db.agora()),
        )
        self.con.execute("UPDATE candidato SET deputado_id=? WHERE sq_candidato=?", (dep_id, r["sq_candidato"]))
        for k in alvo:
            self.idx[k] = dep_id
        self.con.execute("DELETE FROM nome_nao_resolvido WHERE nome=?", (nome.strip(),))
        return dep_id

    def resolver_lista(self, autores: str, contexto: str = "") -> list[tuple[str, str | None]]:
        """'Alan Lopes, Filipe Soares e Fulano' -> [(nome, id), ...]"""
        partes = re.split(r",|;|\s+[eE]\s+(?=[A-ZÁÉÍÓÚ])", autores or "")
        partes = [p.strip().rstrip(".").strip() for p in partes]
        return [(p, self.resolver(p, contexto)) for p in partes if p]
