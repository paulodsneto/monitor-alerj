#!/usr/bin/env bash
# Persistência do banco entre execuções do CI, num release do próprio repositório.
#
# O banco interno tem dados que NÃO são publicados no site (nomes de servidores, doadores e
# sócios pessoa física, CPF mascarado). Por isso ele só sai daqui CIFRADO (AES-256, PBKDF2) com
# a chave do secret ESTADO_CHAVE. Sem a chave, o arquivo no release é inútil para terceiros.
#
#   scripts/estado.sh baixar   -> data/db/monitor.db (se houver estado salvo)
#   scripts/estado.sh subir    -> compacta, cifra e publica; mantém os 3 mais recentes
set -euo pipefail
TAG="${ESTADO_TAG:-estado-banco}"
DB="${MONITOR_ALERJ_DB:-data/db/monitor.db}"
: "${ESTADO_CHAVE:?defina o secret ESTADO_CHAVE (frase longa e aleatória)}"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
# zstd quando houver (padrão nos runners do GitHub); gzip como alternativa (runner próprio)
if command -v zstd >/dev/null; then EXT=zst; COMP=(zstd -q -12 -T0 -c); else EXT=gz; COMP=(gzip -6 -c); fi

empacotar() {  # banco -> VACUUM -> compacta -> cifra
  python3 -c "import sqlite3,sys; sqlite3.connect(sys.argv[1]).execute(\"VACUUM INTO '\" + sys.argv[2] + \"'\")" "$1" "$tmp/limpo.db"
  "${COMP[@]}" "$tmp/limpo.db" | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:ESTADO_CHAVE -out "$2"
  rm -f "$tmp/limpo.db"
}
restaurar() {  # arquivo cifrado -> banco
  mkdir -p "$(dirname "$2")"
  case "$1" in *.zst.enc) DES=(zstd -d -q -c) ;; *) DES=(gzip -d -c) ;; esac
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:ESTADO_CHAVE -in "$1" | "${DES[@]}" > "$2"
}

# teste local sem GitHub: scripts/estado.sh testar  (empacota e restaura num diretório temporário)
case "${1:-}" in
  testar)
    empacotar "$DB" "$tmp/t.$EXT.enc"
    restaurar "$tmp/t.$EXT.enc" "$tmp/volta.db"
    python3 -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); print('integridade:', c.execute('PRAGMA integrity_check').fetchone()[0], '| alertas:', c.execute('select count(*) from alerta').fetchone()[0])" "$tmp/volta.db"
    echo "cifrado: $(du -h "$tmp/t.$EXT.enc" | cut -f1) | original: $(du -h "$DB" | cut -f1)"
    if head -c 16 "$tmp/t.$EXT.enc" | grep -q "SQLite"; then echo "ERRO: não cifrou"; exit 1; fi
    ;;
  baixar)
    if ! gh release view "$TAG" >/dev/null 2>&1; then
      echo "sem estado salvo: a primeira execução fará a carga completa (demora; prefira subir o banco local)"; exit 0
    fi
    ultimo="$(gh release view "$TAG" --json assets -q '.assets[].name' | grep -E '^monitor-.*\.db\.(zst|gz)\.enc$' | sort | tail -1 || true)"
    [ -z "$ultimo" ] && { echo "release sem banco"; exit 0; }
    gh release download "$TAG" --pattern "$ultimo" --dir "$tmp"
    mkdir -p "$(dirname "$DB")"
    restaurar "$tmp/$ultimo" "$DB"
    echo "estado restaurado de $ultimo ($(du -h "$DB" | cut -f1))"
    ;;
  subir)
    nome="monitor-$(date -u +%Y%m%dT%H%M).db.$EXT.enc"
    empacotar "$DB" "$tmp/$nome"
    gh release view "$TAG" >/dev/null 2>&1 || gh release create "$TAG" --prerelease --title "Estado do banco (cifrado)" \
      --notes "Banco interno do pipeline, cifrado. Não é um release do software."
    gh release upload "$TAG" "$tmp/$nome"
    # retenção: mantém os 3 mais recentes (se um upload falhar, o anterior continua lá)
    gh release view "$TAG" --json assets -q '.assets[].name' | grep -E '^monitor-.*\.db\.(zst|gz)\.enc$' | sort | head -n -3 |
      while read -r velho; do gh release delete-asset "$TAG" "$velho" -y; done
    echo "estado salvo: $nome ($(du -h "$tmp/$nome" | cut -f1))"
    ;;
  *) echo "uso: $0 baixar|subir"; exit 1 ;;
esac
