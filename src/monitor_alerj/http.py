"""Cliente HTTP educado: pausa entre chamadas, retry com backoff e arquivo bruto.

Todo conteúdo baixado é salvo em data/raw/<coletor>/<AAAA-MM-DD>/<sha256>.<ext> e
registrado em `arquivo_bruto`. Isso dá rastreabilidade: cada alerta pode apontar
para o arquivo exato que o originou, mesmo que a fonte mude ou saia do ar.
"""
from __future__ import annotations

import gzip
import hashlib
import mimetypes
import time
from datetime import date

import httpx

from . import config, db


class ClienteHTTP:
    def __init__(self, coletor: str, con=None, pausa: float | None = None, verify: bool = True):
        self.coletor = coletor
        self.con = con
        self.pausa = config.PAUSA_SEGUNDOS if pausa is None else pausa
        self._ultima = 0.0
        self.client = httpx.Client(
            headers={"User-Agent": config.USER_AGENT, "Accept-Language": "pt-BR,pt;q=0.9"},
            timeout=config.TIMEOUT_SEGUNDOS,
            follow_redirects=True,
            verify=verify,
        )

    def _espera(self) -> None:
        falta = self.pausa - (time.monotonic() - self._ultima)
        if falta > 0:
            time.sleep(falta)
        self._ultima = time.monotonic()

    def get(self, url: str, *, params=None, arquivar: bool = True, **kw) -> httpx.Response:
        return self.request("GET", url, params=params, arquivar=arquivar, **kw)

    def post(self, url: str, *, arquivar: bool = True, **kw) -> httpx.Response:
        return self.request("POST", url, arquivar=arquivar, **kw)

    def request(self, metodo: str, url: str, *, arquivar: bool = True, **kw) -> httpx.Response:
        ultimo_erro: Exception | None = None
        for tentativa in range(1, config.MAX_TENTATIVAS + 1):
            self._espera()
            try:
                resp = self.client.request(metodo, url, **kw)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError(f"HTTP {resp.status_code}", request=resp.request, response=resp)
                resp.raise_for_status()
                if arquivar and config.ARQUIVAR_BRUTO:
                    self._arquivar(str(resp.url), resp)
                return resp
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                ultimo_erro = e
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status and status < 500 and status != 429:
                    raise
                time.sleep(min(60, 2 ** tentativa))
        raise RuntimeError(f"{metodo} {url} falhou após {config.MAX_TENTATIVAS} tentativas: {ultimo_erro}")

    def _arquivar(self, url: str, resp: httpx.Response) -> None:
        corpo = resp.content
        sha = hashlib.sha256(corpo).hexdigest()
        ctype = resp.headers.get("content-type", "").split(";")[0].strip()
        ext = (mimetypes.guess_extension(ctype) or ".bin").lstrip(".")
        pasta = config.RAW_DIR / self.coletor / date.today().isoformat()
        pasta.mkdir(parents=True, exist_ok=True)
        caminho = pasta / f"{sha}.{ext}"
        if len(corpo) > 1_000_000:  # brutos grandes (ex.: dump do TCE-RJ) vão comprimidos
            caminho = caminho.with_name(caminho.name + ".gz")
            if not caminho.exists():
                caminho.write_bytes(gzip.compress(corpo, compresslevel=6))
        elif not caminho.exists():
            caminho.write_bytes(corpo)
        if self.con is not None:
            self.con.execute(
                "INSERT OR IGNORE INTO arquivo_bruto (sha256, coletor, url, caminho, bytes, content_type, coletado_em) "
                "VALUES (?,?,?,?,?,?,?)",
                (sha, self.coletor, url, str(caminho.relative_to(config.DATA)), len(corpo), ctype, db.agora()),
            )

    def close(self) -> None:
        self.client.close()
