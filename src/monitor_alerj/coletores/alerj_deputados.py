"""Deputados em exercício: https://www.alerj.rj.gov.br/Deputados/QuemSao (HTML).

Id estável = id do site (/Deputados/PerfilDeputado/{id}). O perfil traz e-mail e partido.
Quem some da lista vira situacao='fora_da_lista' (licença, suplente que saiu, fim de mandato),
sem apagar: o histórico de alertas continua apontando para ele.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .. import db
from .base import Coletor, Contexto

BASE = "https://www.alerj.rj.gov.br"
LISTA = f"{BASE}/Deputados/QuemSao"


class AlerjDeputados(Coletor):
    nome = "alerj_deputados"
    descricao = "ALERJ: deputados em exercício (site oficial)"

    def coletar(self, ctx: Contexto) -> int:
        html = HTMLParser(ctx.http.get(LISTA).text)
        titulo = html.css_first(".lista_deputados h2")
        legislatura = re.sub(r"\s+", " ", titulo.text()).split(" deputados")[0].strip() if titulo else None
        agora, linhas = db.agora(), []
        for bloco in html.css(".controle_deputado"):
            a = bloco.css_first(".nome a")
            if not a:
                continue
            href = a.attributes.get("href", "")
            m = re.search(r"PerfilDeputado/(\d+)", href)
            if not m:
                continue
            img = bloco.css_first("img")
            partido = bloco.css_first(".partido")
            linhas.append({
                "id": m.group(1),
                "nome": re.sub(r"\s+", " ", a.text()).strip(),
                "partido": partido.text().strip() if partido else None,
                "situacao": "exercicio",
                "legislatura": legislatura,
                "foto_url": urljoin(BASE, img.attributes.get("src", "")) if img else None,
                "pagina_url": urljoin(BASE, href),
                "fonte": self.nome,
                "url_origem": LISTA,
                "coletado_em": agora,
            })
            if ctx.limite and len(linhas) >= ctx.limite:
                break
        if len(linhas) < 50 and not ctx.limite:
            # a ALERJ tem 70 cadeiras: lista curta = layout mudou; não marca ninguém como fora
            raise RuntimeError(f"lista de deputados com {len(linhas)} itens: layout do site mudou?")
        # perfil: e-mail (uma chamada por deputado, só para quem ainda não tem)
        com_email = {r["id"] for r in ctx.con.execute("SELECT id FROM deputado WHERE email IS NOT NULL")}
        for l in linhas:
            if l["id"] in com_email:
                l["email"] = ctx.con.execute("SELECT email FROM deputado WHERE id=?", (l["id"],)).fetchone()[0]
                continue
            try:
                perfil = ctx.http.get(l["pagina_url"]).text
                m = re.search(r"[\w.+-]+@alerj\.rj\.gov\.br", perfil)
                l["email"] = m.group(0) if m else None
            except Exception:
                l["email"] = None
        db.upsert(ctx.con, "deputado", linhas, ("id",))
        if not ctx.limite:
            ids = [l["id"] for l in linhas]
            ctx.con.execute(
                f"UPDATE deputado SET situacao='fora_da_lista' WHERE situacao='exercicio' AND id NOT IN ({','.join('?'*len(ids))})",
                ids,
            )
        db.gravar_cursor(ctx.con, self.nome, agora)
        ctx.con.commit()
        return len(linhas)
