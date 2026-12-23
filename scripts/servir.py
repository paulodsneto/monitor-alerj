"""Servidor local do site com suporte a HTTP Range (o DuckDB-WASM lê Parquet por Range,
e o http.server padrão do Python não suporta). Uso: python3 scripts/servir.py [porta]"""
import http.server
import os
import re
import sys
from functools import partial
from pathlib import Path


class RangeHandler(http.server.SimpleHTTPRequestHandler):
    def send_head(self):
        rng = self.headers.get("Range")
        caminho = self.translate_path(self.path)
        if not rng or not os.path.isfile(caminho):
            return super().send_head()
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        tamanho = os.path.getsize(caminho)
        ini = int(m.group(1)) if m.group(1) else tamanho - int(m.group(2))
        fim = int(m.group(2)) if m.group(1) and m.group(2) else tamanho - 1
        fim = min(fim, tamanho - 1)
        f = open(caminho, "rb")
        f.seek(ini)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(caminho))
        self.send_header("Content-Range", f"bytes {ini}-{fim}/{tamanho}")
        self.send_header("Content-Length", str(fim - ini + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self._restante = fim - ini + 1
        return f

    def copyfile(self, source, outputfile):
        restante = getattr(self, "_restante", None)
        if restante is None:
            return super().copyfile(source, outputfile)
        while restante > 0:
            bloco = source.read(min(65536, restante))
            if not bloco:
                break
            outputfile.write(bloco)
            restante -= len(bloco)
        self._restante = None

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        super().end_headers()


if __name__ == "__main__":
    porta = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    raiz = Path(__file__).resolve().parents[1] / "site"
    print(f"servindo {raiz} em http://localhost:{porta}")
    http.server.ThreadingHTTPServer(("0.0.0.0", porta), partial(RangeHandler, directory=str(raiz))).serve_forever()
