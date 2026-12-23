# Monitor ALERJ

Auditoria cívica sobre os deputados estaduais da Assembleia Legislativa do Rio de Janeiro.
Coleta dados públicos todo dia, consolida tudo num SQLite, cruza as fontes e publica um site
estático, sem login, com os alertas e uma área de consulta livre. O cruzamento existe para
apontar **indícios que merecem verificação humana**: o dinheiro das emendas (para quem vai, onde e
quanto já foi pago), quem financiou e prestou serviço à campanha, quem trabalha no gabinete, o
que o deputado propõe e aprova, e como ele aparece no plenário.

> Os alertas não são acusações. São regras automáticas sobre dados públicos, sujeitas a homônimos,
> defasagem entre fontes e erro de cadastro. Toda conclusão exige conferir a evidência na fonte.

## Inspiração

| Projeto | O que foi aproveitado |
|---|---|
| Operação Serenata de Amor (Rosie/Jarbas) | Regra explicável + evidência + link para a fonte; painel navegável sobre os dados |
| Querido Diário (OKBR) | Diário Oficial tratado como dado pesquisável (aqui, o DOERJ via CKAN com busca textual) |
| Brasil.io / Datasette | Banco único consultável no navegador, com consultas prontas |
| Tipologias de controle externo | Empresa recém-aberta, sancionada, inativa, vínculo entre campanha e recurso público |

## Fontes e o que vem de cada uma

| Coletor | Fonte | Conteúdo | Frequência real da fonte |
|---|---|---|---|
| `alerj_deputados` | site ALERJ (Quem São) | 70 deputados, partido, e-mail | sob demanda |
| `emendas_cgpof` | ALERJ/CGPOF (JSON) | emendas impositivas: autor, objeto, beneficiário, CNPJ, município, SEI, empenhado/liquidado/pago (SIAFE-Rio) | diária |
| `emendas_redeplan` | SEPLAG/Redeplan (CSV) | número de cada empenho (NE) por emenda; SEI | bimestral |
| `alerj_proposicoes` (+`_detalhe`) | Lotus Domino da ALERJ via proxy www3 | PL, PLC, PEC, PR, PDL, indicações, requerimentos (inclusive de informação), autoria, regime | contínua |
| `alerj_leis` | CONTLEI (Domino) | leis ordinárias e complementares, autoria | contínua |
| `alerj_faltas` | Ordem do Dia (Domino) | faltas mensais por deputado | mensal |
| `alerj_pauta` | Ordem do Dia (www2) | pauta do plenário: proposição, autoria, fase, pareceres | diária |
| `alerj_servidores_gabinete` | PDF Res. 178/2019 | servidores por gabinete, símbolo, vencimentos | mensal |
| `alerj_contratos` | Portal da Transparência ALERJ (export Livewire) | contratos da Assembleia | mensal |
| `tse` / `tse_contas` | TSE (CDN, leitura parcial do zip por HTTP Range) | candidaturas 2022/2026, bens, doadores e fornecedores de campanha | por eleição |
| `tcerj_*` | API TCE-RJ | contratos e compras diretas do Estado, contratos municipais, empenhos do Estado por favorecido | diária |
| `doerj` | CKAN estadual (JSON diário do DOERJ) | Parte II inteira + atos do Executivo que citam emenda, deputado, CNPJ ou SEI já conhecidos | diária (~20h) |
| `cgu_sancoes` | CGU (download sem chave) | CEIS e CNEP (pessoas jurídicas) | diária |
| `cnpj` | minhareceita.org / BrasilAPI | cadastro e sócios dos CNPJs que aparecem nas outras fontes | cache de 90 dias |

### Lacunas conhecidas

- **Voto nominal por deputado:** a ALERJ não publica; só o placar aparece na nota taquigráfica. Caminho: pedido via LAI.
- **Verba de gabinete (DOCIGP):** a navegação abaixo da lista é Livewire com lazy-load e respondeu 500 sem navegador. Precisa de Playwright (fase 2).
- **PNCP:** recusou conexões desta rede durante o levantamento. Os contratos vêm do TCE-RJ.
- **Presença por sessão:** só existe o consolidado mensal de faltas.
- **Capital:** o município do Rio não está no SIGFIS do TCE-RJ.
- **Mudança de nome da legislatura:** o banco Domino é `scpro2327.nsf` (2023-2027). Em fev/2027 muda; ajuste `BANCO` em `coletores/alerj_legislativo.py`.

## Regras de cruzamento

| Regra | Severidade | O que procura |
|---|---|---|
| `emenda_beneficiario_sancionado` | alta | beneficiário de emenda com sanção vigente no CEIS/CNEP |
| `emenda_beneficiario_inativo` | alta | CNPJ beneficiário não ativo na Receita |
| `fornecedor_campanha_beneficiario_emenda` | alta | fornecedor da campanha recebe emenda do mesmo deputado |
| `doador_socio_beneficiario_emenda` | alta | doador da campanha é sócio do beneficiário da emenda (CPF mascarado + nome) |
| `emenda_beneficiario_recem_aberto` | atenção | entidade aberta menos de 1 ano antes do exercício da emenda |
| `assessor_socio_beneficiario_emenda` | atenção | servidor do gabinete com nome de sócio do beneficiário (checar homônimo) |
| `assessor_fornecedor_campanha` | atenção | servidor do gabinete foi fornecedor ou é sócio de fornecedor da campanha |
| `fornecedor_campanha_contratado_poder_publico` | atenção | fornecedor de campanha contratado por Estado/município depois da eleição |
| `beneficiarios_mesmo_endereco` | atenção | beneficiários diferentes no mesmo endereço |
| `concentracao_emendas_beneficiario` | info | mais de 30% do valor anual do deputado num só CNPJ |
| `faltas_mes` | info | 4 ou mais faltas no mês |

Cada regra é uma consulta SQL em `src/monitor_alerj/regras/__init__.py`. Para criar uma regra,
acrescente um `Regra(...)` à lista, devolvendo `deputado_id, chave, titulo, detalhe, evidencia`.
O status do alerta (`novo`, `em_analise`, `descartado`, `confirmado`) é do analista e as regras
nunca o sobrescrevem.

## Site público

Página estática (`site/`), sem servidor e sem login:

- **Alertas para verificação:** lista filtrável por severidade, regra, deputado e partido, com busca
  textual, evidência, "como verificar" e links compartilháveis (`?dep=310&sev=atencao`).
- **Consultar e cruzar dados** (modal):
  - *Ficha*: tudo sobre um deputado, um CNPJ ou um município (link direto: `?ficha=cnpj:00000000000000`);
  - *Cruzamentos prontos*: emenda x contratos, emenda x pagamentos do Estado, fornecedor de
    campanha x dinheiro público, situação cadastral dos beneficiários, emendas x contratos por
    município, painel comparativo dos deputados;
  - *Cruzar bases*: o usuário escolhe duas bases e a chave comum (deputado, CNPJ, município, emenda);
  - *SQL*: consulta livre, só leitura;
  - *Bases*: descrição e colunas de cada base. Todo resultado baixa em CSV.
- **Perguntas frequentes** (modal): como usar a plataforma, ler e conferir alertas e cruzar as bases,
  com busca nas perguntas, receitas de cruzamento e botões "Experimentar" que abrem a consulta já
  configurada. Os exemplos de SQL da F.A.Q são executados nos testes, para nunca ensinarem consulta quebrada.
- **Tema** claro, escuro ou do sistema (ícones no cabeçalho), guardado no navegador. O botão de ajuda tem um sinal de atenção que some depois da primeira visita à F.A.Q.

Como funciona: `monitor-alerj exportar` gera `site/dados/` (JSON pequenos + Parquet, ~12 MB). A
consulta roda no navegador com DuckDB-WASM, que lê dos Parquet só as colunas e blocos que cada
consulta usa (HTTP Range). O motor (~7 MB, CDN jsDelivr) só carrega quando o modal abre.

Pré-visualização local:

```bash
.venv/bin/monitor-alerj exportar
python3 scripts/servir.py          # http://localhost:8765 (servidor com suporte a Range)
```

### Política de publicação

O site é público e cita pessoas. Por isso a exportação é conservadora:

| Item | No banco interno | No site |
|---|---|---|
| Deputado | nome, partido, e-mail institucional | igual |
| Pessoa jurídica | razão social, CNPJ, endereço, sócios PJ | igual |
| Pessoa física (doador, fornecedor, contratado, sócio, favorecido) | nome e documento mascarado | "Pessoa física", sem documento |
| Servidor de gabinete | nome, símbolo, vencimento | só total por gabinete |
| Bens declarados | tipo, descrição, valor | tipo e valor |
| CPF | só hash (candidato) ou máscara da Receita (doador) | nunca |

Alertas de regras **automáticas** (fatos objetivos sobre deputado e pessoa jurídica) saem assim que
gerados. Alertas de regras **com revisão** (dependem de casamento por nome de pessoa física) só
saem depois que um analista confirma:

```sql
UPDATE alerta SET status = 'confirmado' WHERE id = '...';   -- ou 'descartado'
```

`tests/test_exportar.py` falha o build se algum documento que não seja CNPJ, ou alerta de regra com
revisão não confirmado, aparecer nos dados públicos.

## Publicação (GitHub Actions + Pages)

`.github/workflows/atualizar.yml` roda todo dia às 06:30 (Brasília): restaura o banco, coleta,
roda as regras, exporta, salva o banco e publica o site no GitHub Pages.

Configuração no repositório:

1. **Settings > Pages > Source: GitHub Actions.**
2. **Secret `ESTADO_CHAVE`**: frase longa e aleatória (`openssl rand -base64 48`). O banco interno
   tem dados que não vão para o site; ele só é guardado cifrado (AES-256) num release
   `estado-banco`. Perder a chave = recomeçar a carga do zero.
3. **Primeira carga**: em vez de esperar dias de histórico no CI, suba o banco local:
   `ESTADO_CHAVE=... GH_TOKEN=... scripts/estado.sh subir`. Teste local sem GitHub: `scripts/estado.sh testar`.
4. **Se os sites do governo bloquearem os IPs do GitHub** (o PNCP já recusou conexões no
   levantamento), registre um runner próprio e crie a variável `RUNNER=self-hosted`.

Quando a execução falha, o workflow abre uma issue `falha-coleta` (uma só, sem duplicar).

## Manter atualizado com baixo custo

| Estratégia | Como está implementada | Efeito |
|---|---|---|
| Site estático + consulta no navegador | Pages + DuckDB-WASM sobre Parquet | Sem servidor nem banco no ar: custo fixo zero, escala com o público sem custo |
| Coleta incremental | cursor por fonte, índice `atualizado` do CGPOF, ETag do TSE, hash do PDF | Fonte que não mudou não é baixada |
| Intervalo mínimo por fonte | `intervalo_horas` (20 h diário; 72 h TSE, TCE-RJ contratos, faltas; 168 h empenhos e contratos municipais) | Menos requisições e menos tempo de runner |
| Leitura parcial | zip do TSE por HTTP Range (só o CSV do RJ) | ~140 MB por eleição em vez de ~400 MB |
| Histórico retomável | 40 páginas por tipo por execução | Carga pesada diluída em dias, sem estourar o tempo do job |
| Estado compacto | `VACUUM` + zstd + cifra, 3 versões no release | ~45 MB por versão, sem storage pago |
| Sem bruto no CI | `MONITOR_ALERJ_ARQUIVAR=0` | Runner efêmero não grava o que seria descartado |
| Parquet zstd + Range | row groups de 50 mil linhas | O navegador baixa KB a poucos MB por consulta |
| Falha visível | issue automática + saúde das fontes no site | Ninguém precisa vigiar o job |

Custos esperados:

| Cenário | Custo mensal |
|---|---|
| Repositório público, runner do GitHub, Pages | R$ 0 (Actions e Pages gratuitos para repositório público) |
| Runner próprio na máquina local | R$ 0 (depende de a máquina estar ligada às 06:30) |
| VM pequena no Brasil como runner | de R$ 0 (camada gratuita, sujeita a disponibilidade) a ~R$ 30-50 |
| Tráfego muito alto no site | migrar para Cloudflare Pages ou R2 (egress gratuito) sem mudar o código |

Limites a observar: o job tem teto de 6 h (o diário leva minutos e a primeira carga, cerca de 1 h);
o Pages aceita sites de até 1 GB (hoje ~12 MB de dados); asset de release vai até 2 GB.

## Uso

```bash
cd ~/monitor-alerj
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'   # uma vez
.venv/bin/monitor-alerj init
.venv/bin/monitor-alerj diario          # coleta tudo + regras + relatório
.venv/bin/monitor-alerj status          # última execução de cada fonte
.venv/bin/monitor-alerj painel          # Datasette em http://127.0.0.1:8001
.venv/bin/monitor-alerj exportar        # versão pública para o site (site/dados)
.venv/bin/monitor-alerj coletar -f emendas_cgpof --desde 2026-01-01   # reprocessar uma fonte
.venv/bin/monitor-alerj coletar --forcar                               # ignora o intervalo mínimo
```

Relatório do dia: `data/relatorios/index.html`. No Windows, abra pelo Explorer em
`\\wsl$\Ubuntu\home\<usuário>\monitor-alerj\data\relatorios\index.html`.

Consultas prontas no painel: alertas abertos, perfil do deputado, emendas do deputado, tudo
sobre um CNPJ, busca no Diário Oficial, produção legislativa e saúde da coleta.

### Analisar um alerta

1. Abra o alerta no painel (`alertas_abertos`) e leia a evidência (JSON com ids e valores).
2. Confira na fonte original (emenda no CGPOF, CNPJ na Receita, contrato no TCE-RJ).
3. Registre o resultado: `UPDATE alerta SET status='descartado' WHERE id='...'` (ou `em_analise`, `confirmado`).

### Nomes sem vínculo

Cada sistema escreve o nome do deputado de um jeito. O casamento é automático (nome normalizado,
palavras contidas, candidaturas do TSE). O que não casar aparece no fim do relatório e na tabela
`nome_nao_resolvido`. Resolva em `deploy/apelidos.csv`:

```csv
nome_fonte,deputado_id,observacao
Fulano de Tal,123,apelido usado no CGPOF
```

## Agendamento local (alternativa ao GitHub Actions)

**Opção 1, systemd no WSL** (dispara às 06:30 quando o WSL estiver ligado; `Persistent=true` roda
assim que ele voltar, se o horário foi perdido):

```bash
deploy/instalar-agendamento.sh
```

**Opção 2, Agendador de Tarefas do Windows** (roda mesmo sem terminal aberto):

```powershell
schtasks /Create /TN "Monitor ALERJ" /SC DAILY /ST 06:30 /TR "wsl.exe -d Ubuntu -- bash -lc '~/monitor-alerj/.venv/bin/monitor-alerj diario >> ~/monitor-alerj/data/diario.log 2>&1'"
```

O horário de 06:30 pega o DOERJ da véspera (publicado ~20h), o CGPOF atualizado de madrugada e o
CEIS/CNEP da noite anterior.

## Volume e boas práticas de coleta

- Tudo roda local: custo de nuvem zero. Nenhuma chamada a LLM.
- Execução diária típica: alguns minutos e poucos MB. A primeira carga é maior (TSE lê ~140 MB por
  eleição só do RJ por HTTP Range; o TCE-RJ traz ~28 MB de contratos do Estado).
- O histórico de proposições é retomável: no máximo 40 páginas por tipo por execução, então a
  carga completa da legislatura termina em alguns dias sem pressionar o servidor da ALERJ.
- Pausa de 1 s entre requisições e User-Agent identificado (`MONITOR_ALERJ_PAUSA`, `MONITOR_ALERJ_UA`).
- Arquivo bruto em `data/raw/<fonte>/<dia>/` (prova do que foi lido). O JSON diário do DOERJ e os
  zips do TSE não são guardados brutos. Retenção configurável (`MONITOR_ALERJ_RETENCAO_RAW_DIAS`).
- Downloads grandes só acontecem quando a fonte muda (índice `atualizado` do CGPOF, ETag do TSE,
  hash do PDF da Res. 178).

## LGPD

- Base legal: dados públicos de transparência (LAI) usados para controle social do mandato.
- CPF de candidato não é guardado (só hash). CPF de doador pessoa física é guardado só na máscara
  da Receita (`***nnnnnn**`), a mesma do quadro societário, o que permite o cruzamento sem o CPF.
- Servidores de gabinete: nome, símbolo e vencimento, como publicados pela ALERJ. Sem
  enriquecimento por CPF ou redes sociais.
- O banco interno nunca vai em claro para o repositório: `data/` está no `.gitignore` e o estado do
  CI é cifrado. O que é público está na seção "Política de publicação".

## Estrutura

```
src/monitor_alerj/
  cli.py              comandos
  executor.py         ordem por dependência, isolamento de falhas, log de execução
  http.py             cliente educado (pausa, retry, arquivo bruto)
  zip_remoto.py       leitura parcial de zip por HTTP Range (TSE)
  nomes.py            casamento nome -> deputado
  schema.sql          esquema (proveniência em toda tabela)
  coletores/          um módulo por fonte
  regras/             regras de cruzamento (SQL)
  relatorio/          relatório HTML diário
  exportar.py         versão pública: Parquet/JSON, catálogo de cruzamentos, minimização
site/                 site estático (alertas + modal de consulta com DuckDB-WASM)
scripts/              estado.sh (banco cifrado no release), servir.py (pré-visualização)
.github/workflows/    atualização diária e publicação no Pages
deploy/               timer systemd, metadados do Datasette, apelidos.csv
data/                 banco, brutos e relatórios (fora do git)
```

## Próximos passos

1. DOCIGP (verba de gabinete) com Playwright: lançamentos e comprovantes por deputado, com regras
   de outlier por categoria e fornecedor recorrente entre gabinetes.
2. PNCP quando houver rota: contratações estaduais e municipais por CNPJ.
3. Querido Diário: rastrear a chegada das emendas "fundo a fundo" e "transferência especial" nos
   diários municipais.
4. Ligar empenho da emenda (NE da Redeplan) ao favorecido final no TCE-RJ (`empenho_estado`).
5. Notas taquigráficas: discursos por deputado (busca textual).
6. Pedido via LAI do voto nominal das votações.
