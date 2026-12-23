"""Configuração por variáveis de ambiente, com padrões para uso local."""
from __future__ import annotations

import os
from pathlib import Path

def _raiz() -> Path:
    """Pasta do projeto: MONITOR_ALERJ_HOME > checkout (instalação editável) > pasta atual."""
    if os.environ.get("MONITOR_ALERJ_HOME"):
        return Path(os.environ["MONITOR_ALERJ_HOME"])
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "pyproject.toml").exists():
        return checkout
    return Path.cwd()


RAIZ = _raiz()
DATA = RAIZ / "data"
RAW_DIR = DATA / "raw"
DB_PATH = Path(os.environ.get("MONITOR_ALERJ_DB", DATA / "db" / "monitor.db"))
RELATORIOS_DIR = DATA / "relatorios"

# Coleta educada: as fontes são órgãos públicos com infraestrutura limitada.
USER_AGENT = os.environ.get(
    "MONITOR_ALERJ_UA", "Mozilla/5.0 (compatible; monitor-civico-alerj/0.1)"
)
PAUSA_SEGUNDOS = float(os.environ.get("MONITOR_ALERJ_PAUSA", "1.0"))
TIMEOUT_SEGUNDOS = float(os.environ.get("MONITOR_ALERJ_TIMEOUT", "60"))
MAX_TENTATIVAS = int(os.environ.get("MONITOR_ALERJ_TENTATIVAS", "4"))

# Janela padrão da primeira carga (dias para trás) e da carga diária com sobreposição.
CARGA_INICIAL_DIAS = int(os.environ.get("MONITOR_ALERJ_CARGA_INICIAL_DIAS", "365"))
SOBREPOSICAO_DIAS = int(os.environ.get("MONITOR_ALERJ_SOBREPOSICAO_DIAS", "7"))

# Guardar o bruto em data/raw? No CI efêmero não adianta (o runner é descartado): desligue com 0.
ARQUIVAR_BRUTO = os.environ.get("MONITOR_ALERJ_ARQUIVAR", "1") != "0"

# Retenção do arquivo bruto em dias (0 = guarda tudo). Controle de disco.
RETENCAO_RAW_DIAS = int(os.environ.get("MONITOR_ALERJ_RETENCAO_RAW_DIAS", "180"))

for _d in (RAW_DIR, DB_PATH.parent, RELATORIOS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
