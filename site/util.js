// Utilidades compartilhadas. Todo texto vindo dos dados entra no DOM por textContent:
// as fontes são externas e não confiáveis (proteção contra XSS).

export function el(tag, attrs = {}, ...filhos) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const f of filhos.flat()) if (f !== null && f !== undefined && f !== false) n.append(f instanceof Node ? f : String(f));
  return n;
}

const fmtNum = new Intl.NumberFormat("pt-BR");
const fmtBrl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const fmtData = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short", timeZone: "America/Sao_Paulo" });

export const num = (v) => (v === null || v === undefined || v === "" ? "–" : fmtNum.format(v));
export const brl = (v) => (v === null || v === undefined || v === "" ? "–" : fmtBrl.format(v));
export const dataHora = (iso) => (iso ? fmtData.format(new Date(iso)) : "–");
const fmtDia = new Intl.DateTimeFormat("pt-BR", { day: "2-digit", month: "2-digit", timeZone: "America/Sao_Paulo" });
export const diaMes = (iso) => (iso ? fmtDia.format(new Date(iso)) : "–");

export function cnpjFmt(d) {
  const s = String(d || "").replace(/\D/g, "");
  return s.length === 14 ? `${s.slice(0, 2)}.${s.slice(2, 5)}.${s.slice(5, 8)}/${s.slice(8, 12)}-${s.slice(12)}` : String(d ?? "");
}

export const ehCnpj = (v) => typeof v === "string" && /^\d{14}$/.test(v);
export const ehUrl = (v) => typeof v === "string" && /^https?:\/\//.test(v);

// Tipo de coluna pelo nome: dinheiro, identificador/período (sem separador de milhar) ou contagem.
const T_MOEDA = new Set(["valor", "empenhado", "liquidado", "pago", "pagas", "vencimento", "vencimentos", "capital", "dotacao", "total"]);
const T_CRU = new Set(["ano", "mes", "exercicio", "competencia", "eleicao", "id", "numero", "ordem", "empenho", "emenda", "codigo"]);
function tokens(c) { return c.toLowerCase().split(/[._\s]+/); }
export function tipoColuna(c) {
  const t = tokens(c);
  if (t.some((x) => T_MOEDA.has(x)) && !t[0].startsWith("linhas")) return "moeda";
  if (t.some((x) => T_CRU.has(x))) return "cru";
  return "numero";
}

export function normalizarValor(v) {
  if (typeof v === "bigint") return Number(v);
  if (v instanceof Date) return v.toISOString().slice(0, 10);
  return v;
}

// Rótulos das colunas em português. O CSV baixado mantém os nomes originais (úteis no SQL).
export const ROTULOS = {
  alertas: "Alertas", ano: "Ano", ano_eleicao: "Eleição", autor_nome: "Autor", autoria: "Autoria",
  beneficiario: "Beneficiário", beneficiario_doc: "CNPJ do beneficiário", beneficiario_nome: "Beneficiário",
  cadastro: "Cadastro", capital_social: "Capital social", chave: "Chave", cnae_principal: "Atividade principal (CNAE)",
  cnpj: "CNPJ", competencia: "Mês", contratantes: "Contratantes", contratos: "Contratos", data: "Data",
  data_abertura: "Abertura", data_apresentacao: "Apresentação", data_assinatura: "Assinatura", deputado: "Deputado",
  deputado_id: "Código do deputado", deputados: "Deputados", descricao: "Descrição", desde: "Desde", dias: "Dias",
  doacoes: "Doações", doador_doc: "CNPJ do doador", doador_nome: "Doador", doc: "CNPJ", eleicoes: "Eleições",
  email: "E-mail", emenda: "Emenda", emenda_id: "Emenda", emendas: "Emendas", emendas_pagas: "Emendas pagas",
  emendas_recebidas: "Emendas recebidas", ementa: "Ementa", empenhado: "Empenhado", empenhado_estado: "Empenhado pelo Estado",
  empenho: "Empenho", esfera: "Esfera", faltas: "Faltas", fase: "Fase", favorecido_doc: "CNPJ do favorecido", fim: "Fim",
  fornecedor: "Fornecedor", fornecedor_doc: "CNPJ do fornecedor", fornecedor_nome: "Fornecedor", foto_url: "Foto",
  funcao: "Função", fundamento: "Fundamento", id: "Código", inicio: "Início", itens: "Itens", leis: "Leis",
  liquidado: "Liquidado", logradouro: "Endereço", maior_vencimento: "Maior vencimento", mes: "Mês", modalidade: "Modalidade",
  municipio: "Município", municipio_norm: "Município (padronizado)", natureza_juridica: "Natureza jurídica", nome: "Nome",
  nome_fantasia: "Nome fantasia", nome_fonte: "Nome na fonte", numero: "Número", numero_empenho: "Nº do empenho",
  objeto: "Objeto", ordem: "Ordem", orgao: "Órgão", orgao_executor: "Órgão executor", orgao_nome: "Órgão", orgaos: "Órgãos",
  origem: "Origem", pagina_url: "Página", pago: "Pago", pago_estado: "Pago pelo Estado", partido: "Partido",
  pedidos_informacao: "Pedidos de informação", posicao: "Posição", primeiro_em: "Primeira detecção", principal: "Autor principal",
  processo: "Processo", processo_sei: "Processo SEI", projetos: "Projetos", qualificacao: "Qualificação",
  razao_social: "Razão social", regime: "Regime", regra: "Regra", sancoes: "Sanções", servidores: "Servidores",
  servidores_gabinete: "Servidores no gabinete", sessao: "Sessão", severidade: "Severidade", situacao: "Situação",
  socio: "Sócio", socio_cnpj: "CNPJ do sócio", tipo: "Tipo", tipo_pessoa: "Tipo de pessoa", tipo_prop: "Proposição",
  titulo: "Título", uf: "UF", url: "Fonte", valor: "Valor", valor_campanha: "Valor na campanha",
  valor_contratos: "Valor dos contratos", valor_emendas: "Valor das emendas", valor_empenhado: "Empenhado",
  valor_liquidado: "Liquidado", valor_pago: "Pago", valor_previsto: "Valor previsto", vencimentos_total: "Total de vencimentos",
  versao_fonte: "Versão da fonte",
};
// para colunas criadas no SQL livre: acentua palavras conhecidas
const PALAVRAS = { eleicao: "eleição", eleicoes: "eleições", doacoes: "doações", municipio: "município", municipios: "municípios",
  orgao: "órgão", orgaos: "órgãos", situacao: "situação", descricao: "descrição", funcao: "função", informacao: "informação",
  sancoes: "sanções", proposicoes: "proposições", numero: "número", media: "média", maximo: "máximo", minimo: "mínimo",
  socio: "sócio", socios: "sócios", beneficiario: "beneficiário", beneficiarios: "beneficiários", sessao: "sessão" };

export function rotulo(c) {
  if (c.includes(".")) {  // "Cruzar bases > linhas combinadas": "emendas.objeto" -> "Objeto (emendas)"
    const [base, col] = c.split(".", 2);
    return `${rotulo(col)} (${base.replaceAll("_", " ")})`;
  }
  if (ROTULOS[c]) return ROTULOS[c];
  if (c.startsWith("linhas_")) return `Registros em ${c.slice(7).replaceAll("_", " ")}`;
  const t = c.split("_").map((w) => PALAVRAS[w.toLowerCase()] || w).join(" ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export const plural = (n, um, varios) => `${num(n)} ${n === 1 ? um : varios}`;

const fmtDiaCompleto = new Intl.DateTimeFormat("pt-BR", { timeZone: "UTC" });
/** Textos de data viram DD/MM/AAAA (ou MM/AAAA para mês de competência). */
const SEVERIDADE = { alta: "Alta", atencao: "Atenção", info: "Informativo" };
export function formatarTexto(c, v) {
  if (c === "severidade" && SEVERIDADE[v]) return SEVERIDADE[v];
  if (/^\d{4}-\d{2}-\d{2}$/.test(v)) return fmtDiaCompleto.format(new Date(`${v}T00:00:00Z`));
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(v)) return dataHora(v);
  if (c.endsWith("competencia") && /^\d{4}-\d{2}$/.test(v)) return `${v.slice(5)}/${v.slice(0, 4)}`;
  return v;
}

/** Tabela de resultados. opcoes: aoClicarCnpj(cnpj), nomeArquivo, ms (tempo da consulta), max. */
export function tabela(colunas, linhas, opcoes = {}) {
  const max = opcoes.max ?? 1000;
  // tipo de cada coluna pelos valores: número (moeda, contagem ou identificador como ano) ou texto
  const tipos = Object.fromEntries(colunas.map((c) => {
    const v = linhas.map((l) => l[c]).find((x) => x !== null && x !== undefined);
    return [c, typeof v === "number" || typeof v === "bigint" ? tipoColuna(c) : "texto"];
  }));
  const classe = (c) => (tipos[c] === "moeda" || tipos[c] === "numero" ? "n" : tipos[c] === "cru" ? "cru" : null);
  const corpo = el("tbody");
  for (const linha of linhas.slice(0, max)) {
    const tr = el("tr");
    for (const c of colunas) {
      const v = normalizarValor(linha[c]);
      let td;
      if (typeof v === "number") {
        td = el("td", { class: classe(c), text: tipos[c] === "moeda" ? brl(v) : tipos[c] === "cru" ? String(v) : num(v) });
      } else if (ehCnpj(v) && opcoes.aoClicarCnpj) {
        td = el("td", { class: "cru" }, el("button", { class: "link-cnpj", type: "button", text: cnpjFmt(v), title: "Abrir a ficha deste CNPJ", onclick: () => opcoes.aoClicarCnpj(v) }));
      } else if (ehUrl(v)) {
        td = el("td", { class: "cru" }, el("a", { href: v, target: "_blank", rel: "noopener noreferrer", text: "abrir na fonte" }));
      } else {
        const txt = v === null || v === undefined ? "" : formatarTexto(c, String(v));
        td = txt.length <= 28 ? el("td", { text: txt, class: "curto" })
          : el("td", {}, el("div", { class: "corte", title: txt.length > 160 ? txt : null, text: txt }));
      }
      tr.append(td);
    }
    corpo.append(tr);
  }
  const cab = el("thead", {}, el("tr", {}, colunas.map((c) => el("th", { text: rotulo(c), class: classe(c), title: c }))));
  const csv = () => baixarCsv(colunas, linhas, opcoes.nomeArquivo || "consulta");
  const resumo = linhas.length > max ? `Mostrando ${num(max)} de ${plural(linhas.length, "linha", "linhas")}` : plural(linhas.length, "linha", "linhas");
  return el("div", {},
    // só números (ex.: resumo do gabinete): tabela do tamanho do conteúdo, sem espalhar colunas
    el("div", { class: "tabela-wrap" }, el("table", { class: Object.values(tipos).includes("texto") ? "res" : "res compacta" }, cab, corpo)),
    el("div", { class: "res-rodape" },
      el("span", { text: opcoes.ms !== undefined ? `${resumo} · consulta em ${num(opcoes.ms)} ms` : resumo }),
      linhas.length ? el("button", { class: "btn peq", type: "button", text: "Baixar CSV", onclick: csv }) : null));
}

export function baixarCsv(colunas, linhas, nome) {
  const esc = (v) => {
    v = normalizarValor(v);
    if (v === null || v === undefined) return "";
    const s = String(v);
    return /[";\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  };
  const txt = "\ufeff" + [colunas.join(";"), ...linhas.map((l) => colunas.map((c) => esc(l[c])).join(";"))].join("\n");
  const a = el("a", { href: URL.createObjectURL(new Blob([txt], { type: "text/csv;charset=utf-8" })), download: `${nome}.csv` });
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}

/** Mesmas macros do exportador Python (exportar.aplicar_macros): filtro saneado ou TRUE. */
export function aplicarMacros(sql, params = {}) {
  return sql.replace(/\{\{(\w+):([\w.]+)\}\}/g, (_, tipo, col) => {
    const v = String(params[tipo] ?? "").trim();
    if (!v) return "TRUE";
    if (tipo === "ano") return /^\d+$/.test(v) ? `${col} = ${parseInt(v, 10)}` : "TRUE";
    if (tipo === "cnpj") { const d = v.replace(/\D/g, ""); return d ? `${col} = '${d}'` : "TRUE"; }
    if (tipo === "dep") return /^[\w-]+$/.test(v) ? `${col} = '${v}'` : "FALSE";
    if (tipo === "mun") return `${col} = upper(strip_accents('${v.replaceAll("'", "''")}'))`;
    return "TRUE";
  });
}

/** SQL do "Cruzar bases": junta duas bases pela chave comum (função pura, testada no CI). */
export function montarSqlLivre(a, b, k, modo, dep) {
  const ca = a.chaves[k], cb = b.chaves[k];
  const filtroDep = !dep ? "TRUE"
    : "deputado" in a.chaves ? `{{dep:a.${a.chaves.deputado}}}`
      : "deputado" in b.chaves ? `{{dep:b.${b.chaves.deputado}}}` : "TRUE";
  const juncao = `FROM ${a.id} a JOIN ${b.id} b ON a.${ca} = b.${cb}\nWHERE a.${ca} IS NOT NULL AND CAST(a.${ca} AS VARCHAR) <> '' AND ${filtroDep}`;
  let sql;
  if (modo === "resumo") {
    // rótulo legível da chave: o nome que corresponde a ela (CNPJ -> empresa, deputado -> deputado)
    const NOME_POR_CHAVE = {
      cnpj: ["beneficiario_nome", "fornecedor_nome", "razao_social", "doador_nome", "nome"],
      deputado: ["deputado", "nome", "nome_fonte"],
      municipio: ["municipio"],
      emenda: ["objeto", "descricao"],
    };
    const nomeA = (NOME_POR_CHAVE[k] || []).find((c) => a.colunas.includes(c) && c !== ca);
    sql = `SELECT a.${ca} AS chave${nomeA ? `, any_value(a.${nomeA}) AS ${nomeA}` : ""},\n` +
      `       COUNT(DISTINCT a) AS linhas_${a.id}, COUNT(DISTINCT b) AS linhas_${b.id}\n${juncao}\n` +
      `GROUP BY a.${ca}\nORDER BY linhas_${b.id} DESC`;
  } else {
    const cols = [...a.colunas.map((c) => `a.${c} AS "${a.id}.${c}"`), ...b.colunas.map((c) => `b.${c} AS "${b.id}.${c}"`)];
    sql = `SELECT ${cols.join(",\n       ")}\n${juncao}`;
  }
  return aplicarMacros(sql, { dep });
}
