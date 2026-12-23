"""Lê um membro de um .zip remoto por HTTP Range, sem baixar o arquivo inteiro.

O zip de prestação de contas do TSE tem ~400 MB com um CSV por UF; o do RJ tem ~20-120 MB.
`zipfile` precisa de um arquivo com seek: esta classe traduz read/seek em requisições Range
com buffer. Corta egress e disco (FinOps) e evita guardar dados de outras UFs.
"""
from __future__ import annotations

import io
import zipfile

import httpx

from . import config

BLOCO = 4 * 1024 * 1024


class ArquivoHTTP(io.RawIOBase):
    def __init__(self, url: str, client: httpx.Client | None = None):
        self.url = url
        self.client = client or httpx.Client(headers={"User-Agent": config.USER_AGENT}, timeout=120, follow_redirects=True)
        h = self.client.head(url)
        h.raise_for_status()
        self.tamanho = int(h.headers["content-length"])
        self.etag = h.headers.get("etag") or h.headers.get("last-modified")
        self.pos = 0
        self._buf_ini, self._buf = -1, b""

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: self.tamanho}[whence]
        self.pos = max(0, base + off)
        return self.pos

    def readinto(self, b):
        n = min(len(b), self.tamanho - self.pos)
        if n <= 0:
            return 0
        if not (self._buf_ini <= self.pos and self.pos + n <= self._buf_ini + len(self._buf)):
            fim = min(self.tamanho, self.pos + max(n, BLOCO)) - 1
            r = self.client.get(self.url, headers={"Range": f"bytes={self.pos}-{fim}"})
            if r.status_code != 206:
                raise RuntimeError(f"servidor não aceitou Range ({r.status_code}) em {self.url}")
            self._buf_ini, self._buf = self.pos, r.content
        ini = self.pos - self._buf_ini
        b[:n] = self._buf[ini:ini + n]
        self.pos += n
        return n


def abrir_membro(url: str, filtro, client: httpx.Client | None = None):
    """Devolve (nome, stream binário, etag) do primeiro membro cujo nome satisfaz `filtro(nome)`."""
    f = ArquivoHTTP(url, client)
    z = zipfile.ZipFile(io.BufferedReader(f, buffer_size=BLOCO))
    for nome in z.namelist():
        if filtro(nome):
            return nome, z.open(nome), f.etag
    raise FileNotFoundError(f"nenhum membro casou o filtro em {url}")


def etag(url: str, client: httpx.Client | None = None) -> str | None:
    c = client or httpx.Client(headers={"User-Agent": config.USER_AGENT}, timeout=60, follow_redirects=True)
    h = c.head(url)
    h.raise_for_status()
    return h.headers.get("etag") or h.headers.get("last-modified")
