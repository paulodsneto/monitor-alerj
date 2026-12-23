-- Esquema do monitor. Toda tabela de fato guarda a proveniência:
-- fonte (coletor), url_origem (onde o dado foi lido) e coletado_em (UTC ISO).
-- Chaves naturais das fontes viram PRIMARY KEY/UNIQUE para a carga ser idempotente (upsert).

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- Controle de execução --------------------------------------------------------
CREATE TABLE IF NOT EXISTS coleta_execucao (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    coletor       TEXT NOT NULL,
    inicio        TEXT NOT NULL,
    fim           TEXT,
    status        TEXT NOT NULL DEFAULT 'rodando',   -- rodando | ok | erro | parcial
    registros     INTEGER DEFAULT 0,
    cursor_antes  TEXT,
    cursor_depois TEXT,
    erro          TEXT
);

-- Cursor de coleta incremental por coletor (última data/página/id processado).
CREATE TABLE IF NOT EXISTS coleta_cursor (
    coletor     TEXT PRIMARY KEY,
    valor       TEXT NOT NULL,
    atualizado  TEXT NOT NULL
);

-- Arquivo bruto guardado em data/raw (prova do que foi lido e quando).
CREATE TABLE IF NOT EXISTS arquivo_bruto (
    sha256      TEXT PRIMARY KEY,
    coletor     TEXT NOT NULL,
    url         TEXT NOT NULL,
    caminho     TEXT NOT NULL,
    bytes       INTEGER NOT NULL,
    content_type TEXT,
    coletado_em TEXT NOT NULL
);

-- Entidades centrais ----------------------------------------------------------
CREATE TABLE IF NOT EXISTS deputado (
    id              TEXT PRIMARY KEY,      -- id estável da ALERJ
    nome            TEXT NOT NULL,         -- nome parlamentar
    nome_civil      TEXT,
    partido         TEXT,
    situacao        TEXT,                  -- exercicio | licenciado | suplente | ex
    legislatura     TEXT,
    email           TEXT,
    foto_url        TEXT,
    pagina_url      TEXT,
    tse_sq_candidato TEXT,                 -- vínculo com o TSE (preenchido pelo casamento de nomes)
    fonte           TEXT NOT NULL,
    url_origem      TEXT,
    coletado_em     TEXT NOT NULL
);

-- Processo legislativo --------------------------------------------------------
CREATE TABLE IF NOT EXISTS proposicao (
    id                 TEXT PRIMARY KEY,   -- ex.: PL-2025-1234
    tipo               TEXT NOT NULL,      -- PL, PLC, PEC, IND, REQ, PR, ...
    numero             TEXT,
    ano                INTEGER,
    ementa             TEXT,
    data_apresentacao  TEXT,
    situacao           TEXT,
    regime             TEXT,
    url                TEXT,
    atualizado_fonte   TEXT,               -- data de última movimentação na fonte
    fonte              TEXT NOT NULL,
    coletado_em        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposicao_autor (
    proposicao_id  TEXT NOT NULL REFERENCES proposicao(id),
    autor_nome     TEXT NOT NULL,          -- como aparece na fonte
    deputado_id    TEXT REFERENCES deputado(id),
    principal      INTEGER DEFAULT 0,
    PRIMARY KEY (proposicao_id, autor_nome)
);

CREATE TABLE IF NOT EXISTS tramitacao (
    proposicao_id  TEXT NOT NULL REFERENCES proposicao(id),
    data           TEXT NOT NULL,
    seq            INTEGER NOT NULL DEFAULT 0,
    descricao      TEXT,
    orgao          TEXT,
    PRIMARY KEY (proposicao_id, data, seq)
);

CREATE TABLE IF NOT EXISTS norma (
    id            TEXT PRIMARY KEY,        -- ex.: LEI-2025-10500
    tipo          TEXT NOT NULL,           -- LEI, LC, DECRETO-LEG, RESOLUCAO
    numero        TEXT,
    ano           INTEGER,
    data          TEXT,
    ementa        TEXT,
    proposicao_id TEXT REFERENCES proposicao(id),
    url           TEXT,
    fonte         TEXT NOT NULL,
    coletado_em   TEXT NOT NULL
);

-- Plenário ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sessao (
    id          TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    tipo        TEXT,                      -- ordinaria | extraordinaria | solene
    descricao   TEXT,
    url         TEXT,
    fonte       TEXT NOT NULL,
    coletado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS presenca (
    sessao_id   TEXT NOT NULL REFERENCES sessao(id),
    deputado_id TEXT NOT NULL REFERENCES deputado(id),
    presente    INTEGER NOT NULL,
    justificativa TEXT,
    PRIMARY KEY (sessao_id, deputado_id)
);

CREATE TABLE IF NOT EXISTS votacao (
    id            TEXT PRIMARY KEY,
    sessao_id     TEXT REFERENCES sessao(id),
    proposicao_id TEXT REFERENCES proposicao(id),
    descricao     TEXT,
    resultado     TEXT,
    sim INTEGER, nao INTEGER, abstencao INTEGER,
    fonte         TEXT NOT NULL,
    coletado_em   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS voto (
    votacao_id  TEXT NOT NULL REFERENCES votacao(id),
    deputado_id TEXT NOT NULL REFERENCES deputado(id),
    voto        TEXT NOT NULL,             -- SIM | NAO | ABSTENCAO | AUSENTE | OBSTRUCAO
    PRIMARY KEY (votacao_id, deputado_id)
);

-- Faltas mensais publicadas pela ALERJ (ordemdia.nsf/presint): não há presença por sessão.
CREATE TABLE IF NOT EXISTS falta_mensal (
    competencia  TEXT NOT NULL,            -- AAAA-MM
    nome_fonte   TEXT NOT NULL,
    deputado_id  TEXT REFERENCES deputado(id),
    faltas       INTEGER NOT NULL DEFAULT 0,
    dias         TEXT,
    publicado_em TEXT,
    url          TEXT,
    fonte        TEXT NOT NULL,
    coletado_em  TEXT NOT NULL,
    PRIMARY KEY (competencia, nome_fonte)
);

-- Itens da Ordem do Dia (pauta do plenário).
CREATE TABLE IF NOT EXISTS pauta_item (
    data         TEXT NOT NULL,
    ordem        INTEGER NOT NULL,
    sessao       TEXT,
    fase         TEXT,                     -- REDAÇÃO FINAL, EM VOTAÇÃO - DISCUSSÃO ÚNICA, ...
    tipo_prop    TEXT,                     -- PROJETO DE LEI, PROJETO DE RESOLUÇÃO, ...
    numero       INTEGER,
    ano          INTEGER,
    autoria      TEXT,
    deputado_id  TEXT REFERENCES deputado(id),
    ementa       TEXT,
    pareceres    TEXT,
    url          TEXT,
    fonte        TEXT NOT NULL,
    coletado_em  TEXT NOT NULL,
    PRIMARY KEY (data, sessao, ordem)
);

-- Dinheiro ligado ao mandato --------------------------------------------------
CREATE TABLE IF NOT EXISTS despesa_gabinete (
    id              TEXT PRIMARY KEY,      -- hash dos campos da fonte
    deputado_id     TEXT REFERENCES deputado(id),
    competencia     TEXT,                  -- AAAA-MM
    data            TEXT,
    categoria       TEXT,
    fornecedor_doc  TEXT,                  -- CNPJ (14) ou CPF mascarado
    fornecedor_nome TEXT,
    valor           REAL NOT NULL,
    documento       TEXT,
    fonte           TEXT NOT NULL,
    url_origem      TEXT,
    coletado_em     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS servidor_gabinete (
    id          TEXT PRIMARY KEY,
    deputado_id TEXT REFERENCES deputado(id),
    nome        TEXT NOT NULL,
    cargo       TEXT,
    lotacao     TEXT,
    competencia TEXT,
    remuneracao REAL,
    fonte       TEXT NOT NULL,
    coletado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS emenda (
    id               TEXT PRIMARY KEY,     -- código da emenda na fonte
    ano              INTEGER,
    deputado_id      TEXT REFERENCES deputado(id),
    autor_nome       TEXT,
    tipo             TEXT,                 -- individual impositiva | bancada | comissao
    objeto           TEXT,
    beneficiario_doc TEXT,
    beneficiario_nome TEXT,
    municipio        TEXT,
    orgao_executor   TEXT,
    valor_previsto   REAL,
    valor_empenhado  REAL,
    valor_liquidado  REAL,
    valor_pago       REAL,
    situacao         TEXT,
    processo_sei     TEXT,
    fonte            TEXT NOT NULL,
    url_origem       TEXT,
    coletado_em      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contratacao (
    id              TEXT PRIMARY KEY,      -- id na fonte (PNCP, TCE-RJ, ALERJ)
    origem          TEXT NOT NULL,         -- pncp | tcerj | alerj | transparencia_rj
    orgao_doc       TEXT,
    orgao_nome      TEXT,
    esfera          TEXT,                  -- estadual | municipal
    municipio       TEXT,
    modalidade      TEXT,
    objeto          TEXT,
    fornecedor_doc  TEXT,
    fornecedor_nome TEXT,
    valor           REAL,
    data_publicacao TEXT,
    data_assinatura TEXT,
    url             TEXT,
    fonte           TEXT NOT NULL,
    coletado_em     TEXT NOT NULL
);

-- Empenhos do Estado (TCE-RJ empenho_estado): uma linha por empenho/mês de movimento.
CREATE TABLE IF NOT EXISTS empenho_estado (
    id              TEXT PRIMARY KEY,
    ano             INTEGER,
    mes             INTEGER,
    orgao_nome      TEXT,
    numero_empenho  TEXT,
    tipo_pessoa     TEXT,
    favorecido_doc  TEXT,                  -- CNPJ ou CPF já mascarado pela fonte
    funcao          TEXT,
    empenhado       REAL,
    liquidado       REAL,
    pago            REAL,
    fonte           TEXT NOT NULL,
    coletado_em     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS emenda_empenho (
    emenda_id   TEXT NOT NULL,
    empenho     TEXT NOT NULL,             -- ex.: 2026NE01080
    descricao   TEXT,
    empenhado   REAL, liquidado REAL, pago REAL,
    posicao     TEXT,                      -- período do relatório (ex.: 10 / 2026)
    fonte       TEXT NOT NULL,
    coletado_em TEXT NOT NULL,
    PRIMARY KEY (emenda_id, empenho)
);

-- Diário Oficial (DOERJ) ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS doerj_ato (
    id_materia  TEXT PRIMARY KEY,          -- mesmo id da busca da IOERJ
    data        TEXT NOT NULL,
    parte       TEXT,
    orgao       TEXT,
    tipo        TEXT,
    texto       TEXT,
    fonte       TEXT NOT NULL,
    coletado_em TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS doerj_ato_fts USING fts5(
    texto, orgao, tipo, content='doerj_ato', content_rowid='rowid', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS doerj_ato_ai AFTER INSERT ON doerj_ato BEGIN
    INSERT INTO doerj_ato_fts(rowid, texto, orgao, tipo) VALUES (new.rowid, new.texto, new.orgao, new.tipo);
END;
CREATE TRIGGER IF NOT EXISTS doerj_ato_ad AFTER DELETE ON doerj_ato BEGIN
    INSERT INTO doerj_ato_fts(doerj_ato_fts, rowid, texto, orgao, tipo) VALUES ('delete', old.rowid, old.texto, old.orgao, old.tipo);
END;
CREATE TRIGGER IF NOT EXISTS doerj_ato_au AFTER UPDATE ON doerj_ato BEGIN
    INSERT INTO doerj_ato_fts(doerj_ato_fts, rowid, texto, orgao, tipo) VALUES ('delete', old.rowid, old.texto, old.orgao, old.tipo);
    INSERT INTO doerj_ato_fts(rowid, texto, orgao, tipo) VALUES (new.rowid, new.texto, new.orgao, new.tipo);
END;

-- Campanha (TSE) -----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS candidato (
    sq_candidato   TEXT PRIMARY KEY,
    ano_eleicao    INTEGER NOT NULL,
    nome           TEXT,
    nome_urna      TEXT,
    numero         TEXT,
    partido        TEXT,
    situacao_turno TEXT,                   -- ELEITO POR QP | ELEITO POR MÉDIA | SUPLENTE | NÃO ELEITO
    cpf_hash       TEXT,                   -- só o hash (LGPD); o CPF completo não é guardado
    deputado_id    TEXT REFERENCES deputado(id),
    fonte          TEXT NOT NULL,
    coletado_em    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS candidato_bem (
    sq_candidato TEXT NOT NULL,
    ordem        INTEGER NOT NULL,
    tipo         TEXT,
    descricao    TEXT,
    valor        REAL,
    PRIMARY KEY (sq_candidato, ordem)
);

CREATE TABLE IF NOT EXISTS campanha_receita (
    id             TEXT PRIMARY KEY,
    ano_eleicao    INTEGER NOT NULL,
    tse_sq_candidato TEXT NOT NULL,
    deputado_id    TEXT REFERENCES deputado(id),
    doador_doc     TEXT,                   -- CPF mascarado / CNPJ
    doador_nome    TEXT,
    valor          REAL,
    data           TEXT,
    origem         TEXT,                   -- PF, partido, fundo, próprio
    fonte          TEXT NOT NULL,
    coletado_em    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS campanha_despesa (
    id             TEXT PRIMARY KEY,
    ano_eleicao    INTEGER NOT NULL,
    tse_sq_candidato TEXT NOT NULL,
    deputado_id    TEXT REFERENCES deputado(id),
    fornecedor_doc TEXT,
    fornecedor_nome TEXT,
    valor          REAL,
    data           TEXT,
    descricao      TEXT,
    fonte          TEXT NOT NULL,
    coletado_em    TEXT NOT NULL
);

-- Enriquecimento -----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS empresa (
    cnpj           TEXT PRIMARY KEY,
    razao_social   TEXT,
    nome_fantasia  TEXT,
    data_abertura  TEXT,
    situacao       TEXT,
    cnae_principal TEXT,
    natureza_juridica TEXT,               -- código RFB; 1xxx = administração pública
    municipio      TEXT,
    uf             TEXT,
    logradouro     TEXT,
    capital_social REAL,
    fonte          TEXT NOT NULL,
    coletado_em    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS empresa_socio (
    cnpj        TEXT NOT NULL REFERENCES empresa(cnpj),
    nome        TEXT NOT NULL,
    doc_mascarado TEXT,                    -- a Receita publica CPF de sócio já mascarado
    qualificacao TEXT,
    desde       TEXT,
    PRIMARY KEY (cnpj, nome)
);

CREATE TABLE IF NOT EXISTS sancao (
    id          TEXT PRIMARY KEY,
    cadastro    TEXT NOT NULL,             -- CEIS | CNEP | CEPIM
    doc         TEXT NOT NULL,
    nome        TEXT,
    orgao       TEXT,
    inicio      TEXT,
    fim         TEXT,
    fundamento  TEXT,
    fonte       TEXT NOT NULL,
    coletado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nome_nao_resolvido (
    nome        TEXT PRIMARY KEY,
    contexto    TEXT,
    ocorrencias INTEGER NOT NULL DEFAULT 1,
    visto_em    TEXT NOT NULL
);

-- Saída das regras -----------------------------------------------------------------
-- Um alerta é um INDÍCIO para verificação humana, não uma conclusão.
CREATE TABLE IF NOT EXISTS alerta (
    id           TEXT PRIMARY KEY,         -- hash(regra + chave) => não duplica entre execuções
    regra        TEXT NOT NULL,
    severidade   TEXT NOT NULL,            -- info | atencao | alta
    deputado_id  TEXT REFERENCES deputado(id),
    titulo       TEXT NOT NULL,
    detalhe      TEXT,
    evidencia    TEXT,                     -- JSON com ids/valores/urls das fontes
    primeiro_em  TEXT NOT NULL,
    ultimo_em    TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'novo'  -- novo | em_analise | descartado | confirmado | obsoleto
);

CREATE INDEX IF NOT EXISTS ix_desp_forn   ON despesa_gabinete(fornecedor_doc);
CREATE INDEX IF NOT EXISTS ix_emenda_dep  ON emenda(deputado_id);
CREATE INDEX IF NOT EXISTS ix_emenda_ben  ON emenda(beneficiario_doc);
CREATE INDEX IF NOT EXISTS ix_contr_forn  ON contratacao(fornecedor_doc);
CREATE INDEX IF NOT EXISTS ix_emp_fav     ON empenho_estado(favorecido_doc);
CREATE INDEX IF NOT EXISTS ix_rec_doador  ON campanha_receita(doador_doc);
CREATE INDEX IF NOT EXISTS ix_cdesp_forn  ON campanha_despesa(fornecedor_doc);
CREATE INDEX IF NOT EXISTS ix_doerj_data   ON doerj_ato(data);
CREATE INDEX IF NOT EXISTS ix_cand_dep    ON candidato(deputado_id);
CREATE INDEX IF NOT EXISTS ix_alerta_dep  ON alerta(deputado_id, severidade);
