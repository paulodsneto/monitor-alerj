// Modal de consulta: DuckDB-WASM roda no navegador e lê os Parquet publicados por HTTP Range.
// Custo de servidor zero: o processamento acontece no aparelho de quem consulta e só as
// colunas/blocos usados por cada consulta são baixados.
import { el, tabela, aplicarMacros, cnpjFmt, montarSqlLivre, plural } from "./util.js";

const DUCKDB_VERSAO = "1.32.0";
const DUCKDB_URL = `https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@${DUCKDB_VERSAO}/+esm`;
const LIMITE_LINHAS = 5000;
const ROTULO_CHAVE = { deputado: "Deputado", cnpj: "CNPJ", municipio: "Município", emenda: "Emenda" };

const $ = (id) => document.getElementById(id);
let conn = null;
let catalogo = null;
let pronto = null;

function status(txt, erro = false) {
  const m = $("motor");
  m.textContent = txt;
  m.classList.toggle("erro", erro);
}

async function motor(versao) {
  if (pronto) return pronto;
  pronto = (async () => {
    status("Carregando o motor de consulta (cerca de 7 MB, só na primeira vez)…");
    const duckdb = await import(DUCKDB_URL);
    const bundle = await duckdb.selectBundle(duckdb.getJsDelivrBundles());
    const workerUrl = URL.createObjectURL(new Blob([`importScripts("${bundle.mainWorker}");`], { type: "text/javascript" }));
    const db = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), new Worker(workerUrl));
    await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
    URL.revokeObjectURL(workerUrl);
    conn = await db.connect();
    const v = encodeURIComponent(versao || "");
    for (const ds of catalogo.datasets) {
      const arquivo = `${ds.id}.parquet`;
      const url = new URL(`dados/${arquivo}?v=${v}`, location.href).href;
      await db.registerFileURL(arquivo, url, duckdb.DuckDBDataProtocol.HTTP, false);
      await conn.query(`CREATE OR REPLACE VIEW ${ds.id} AS SELECT * FROM read_parquet('${arquivo}')`);
    }
    status(`Pronto. ${catalogo.datasets.length} bases disponíveis; as consultas rodam no seu navegador.`);
  })();
  pronto.catch((e) => { pronto = null; status(`Não foi possível carregar o motor de consulta: ${e.message}`, true); });
  return pronto;
}

async function consultar(sql) {
  const t0 = performance.now();
  const res = await conn.query(`SELECT * FROM (${sql}) LIMIT ${LIMITE_LINHAS + 1}`);
  const colunas = res.schema.fields.map((f) => f.name);
  const linhas = res.toArray().map((r) => r.toJSON());
  return { colunas, linhas, ms: Math.round(performance.now() - t0) };
}

/** Executa e desenha num contêiner; erros aparecem no lugar do resultado. */
async function executarEm(alvo, sql, nomeArquivo) {
  alvo.replaceChildren(el("p", { class: "pequeno", text: "Consultando…" }));
  try {
    const { colunas, linhas, ms } = await consultar(sql);
    const aviso = linhas.length > LIMITE_LINHAS ? el("p", { class: "pequeno", text: `Resultado cortado em ${LIMITE_LINHAS} linhas. Refine os filtros.` }) : null;
    alvo.replaceChildren(
      tabela(colunas, linhas.slice(0, LIMITE_LINHAS), { aoClicarCnpj: (c) => abrirFicha("cnpj", c), nomeArquivo, ms }),
      aviso || "");
    return linhas.length;
  } catch (e) {
    alvo.replaceChildren(el("p", { class: "erro-consulta", text: e.message }));
    return -1;
  }
}

// --- abas -----------------------------------------------------------------------------
function trocarAba(nome) {
  for (const b of document.querySelectorAll(".aba")) b.setAttribute("aria-selected", String(b.dataset.aba === nome));
  for (const p of document.querySelectorAll(".painel")) p.hidden = p.dataset.painel !== nome;
}

function opcoesDeputados(select, comVazio) {
  select.replaceChildren(...(comVazio ? [el("option", { value: "", text: "Todos" })] : []),
    ...catalogo.deputados.map((d) => el("option", { value: d.id, text: `${d.nome}${d.partido ? ` (${d.partido})` : ""}${d.situacao !== "exercicio" ? " · fora do exercício" : ""}` })));
}

// --- ficha ----------------------------------------------------------------------------
function ajustarCampoFicha() {
  const tipo = $("ficha-tipo").value;
  const rotulo = $("ficha-valor-rotulo").querySelector("span");
  $("ficha-dep").hidden = tipo !== "deputado";
  $("ficha-texto").hidden = tipo === "deputado";
  rotulo.textContent = { deputado: "Deputado", cnpj: "CNPJ", municipio: "Município" }[tipo];
  $("ficha-texto").placeholder = tipo === "cnpj" ? "00.000.000/0000-00" : "ex.: Niterói";
  if (tipo === "municipio") $("ficha-texto").setAttribute("list", "lista-municipios"); else $("ficha-texto").removeAttribute("list");
}

async function abrirFicha(tipo, valor) {
  trocarAba("ficha");
  $("ficha-tipo").value = tipo;
  ajustarCampoFicha();
  if (tipo === "deputado") $("ficha-dep").value = valor; else $("ficha-texto").value = tipo === "cnpj" ? cnpjFmt(valor) : valor;
  await desenharFicha();
}

async function desenharFicha() {
  const tipo = $("ficha-tipo").value;
  const valor = tipo === "deputado" ? $("ficha-dep").value : $("ficha-texto").value.trim();
  const saida = $("ficha-saida");
  if (!valor) { saida.replaceChildren(el("p", { class: "pequeno", text: "Informe um valor." })); return; }
  const chave = { deputado: "dep", cnpj: "cnpj", municipio: "mun" }[tipo];
  await motor();
  const titulo = tipo === "deputado" ? $("ficha-dep").selectedOptions[0]?.textContent : tipo === "cnpj" ? cnpjFmt(valor) : valor;
  saida.replaceChildren(el("h3", { text: titulo }));
  // seções em sequência: a primeira aparece rápido e as demais vão chegando
  for (const s of catalogo.fichas[tipo]) {
    const alvo = el("div");
    const contador = el("span", { class: "pequeno" });
    saida.append(el("section", { class: "secao" }, el("h4", {}, s.titulo, contador), alvo));
    const n = await executarEm(alvo, aplicarMacros(s.sql, { [chave]: valor }), `${tipo}-${s.titulo}`);
    contador.textContent = n > LIMITE_LINHAS ? `mais de ${LIMITE_LINHAS} linhas` : n > 0 ? plural(n, "linha", "linhas") : n === 0 ? "nada encontrado" : "";
    if (n === 0) { alvo.replaceChildren(); alvo.parentElement.classList.add("vazia"); }
  }
}

// --- cruzamentos prontos --------------------------------------------------------------
function ajustarPronto() {
  const cz = catalogo.cruzamentos.find((c) => c.id === $("pronto-id").value);
  $("pronto-desc").textContent = cz.descricao;
  for (const l of document.querySelectorAll("#pronto-filtros [data-filtro]")) l.hidden = !cz.filtros.includes(l.dataset.filtro);
  $("pronto-saida").replaceChildren();
}

async function executarPronto() {
  const cz = catalogo.cruzamentos.find((c) => c.id === $("pronto-id").value);
  await motor();
  const params = { dep: $("pronto-dep").value, ano: $("pronto-ano").value, mun: $("pronto-mun").value };
  await executarEm($("pronto-saida"), aplicarMacros(cz.sql, params), cz.id);
}

// --- cruzamento livre -----------------------------------------------------------------
const dsPorId = (id) => catalogo.datasets.find((d) => d.id === id);

function ajustarLivre() {
  const a = dsPorId($("livre-a").value), b = dsPorId($("livre-b").value);
  const comuns = Object.keys(a.chaves).filter((k) => k in b.chaves);
  $("livre-chave").replaceChildren(...(comuns.length
    ? comuns.map((k) => el("option", { value: k, text: ROTULO_CHAVE[k] || k }))
    : [el("option", { value: "", text: "sem chave em comum" })]));
  $("livre-ir").disabled = !comuns.length;
  const temDep = "deputado" in a.chaves || "deputado" in b.chaves;
  $("livre-dep").disabled = !temDep;
}

function sqlLivre() {
  return montarSqlLivre(dsPorId($("livre-a").value), dsPorId($("livre-b").value),
    $("livre-chave").value, $("livre-modo").value, $("livre-dep").value);
}

async function executarLivre() {
  const sql = sqlLivre();
  $("livre-sql").textContent = sql;
  await motor();
  await executarEm($("livre-saida"), sql, `${$("livre-a").value}-x-${$("livre-b").value}`);
}

// --- SQL livre ------------------------------------------------------------------------
async function executarSql() {
  const sql = $("sql-texto").value.trim().replace(/;+\s*$/, "");
  const alvo = $("sql-saida");
  // só leitura: uma instrução, SELECT/WITH, sem acesso a arquivo/rede/extensões
  if (!/^(select|with)\b/i.test(sql) || /;/.test(sql) || /\b(copy|attach|install|load|pragma|export|read_csv|read_json|read_parquet|read_text|http)\b/i.test(sql)) {
    alvo.replaceChildren(el("p", { class: "erro-consulta", text: "Use uma única consulta SELECT (ou WITH) sobre as bases listadas." }));
    return;
  }
  await motor();
  await executarEm(alvo, sql, "consulta-sql");
}

// --- bases ----------------------------------------------------------------------------
function desenharBases() {
  $("bases-saida").replaceChildren(el("div", { class: "bases-grid" }, catalogo.datasets.map((d) =>
    el("div", { class: "base" },
      el("h4", { text: d.titulo }),
      el("code", { text: d.id }),
      el("p", { class: "pequeno", text: d.descricao }),
      el("div", { class: "chips" }, Object.keys(d.chaves).map((k) => el("span", { class: "chip", text: `cruza por ${ROTULO_CHAVE[k] || k}` }))),
      el("details", {}, el("summary", { class: "pequeno", text: `${d.colunas.length} colunas · ${(d.bytes / 1e6).toFixed(1)} MB` }),
        el("p", { class: "pequeno", text: d.colunas.join(", ") }))))));
}

// --- início ---------------------------------------------------------------------------
export async function iniciar({ versao }) {
  catalogo = await fetch(`dados/catalogo.json?v=${encodeURIComponent(versao || "")}`).then((r) => r.json());
  opcoesDeputados($("ficha-dep"), false);
  opcoesDeputados($("pronto-dep"), true);
  opcoesDeputados($("livre-dep"), true);
  $("pronto-ano").replaceChildren(el("option", { value: "", text: "Todos" }), ...catalogo.anos.map((a) => el("option", { value: a, text: a })));
  $("lista-municipios").replaceChildren(...catalogo.municipios.map((m) => el("option", { value: m })));
  $("pronto-id").replaceChildren(...catalogo.cruzamentos.map((c) => el("option", { value: c.id, text: c.titulo })));
  for (const id of ["livre-a", "livre-b"]) $(id).replaceChildren(...catalogo.datasets.map((d) => el("option", { value: d.id, text: d.titulo })));
  $("livre-a").value = "emendas";
  $("livre-b").value = "contratos";

  for (const b of document.querySelectorAll(".aba")) b.addEventListener("click", () => trocarAba(b.dataset.aba));
  $("ficha-tipo").addEventListener("change", ajustarCampoFicha);
  $("ficha-ir").addEventListener("click", desenharFicha);
  $("ficha-texto").addEventListener("keydown", (e) => { if (e.key === "Enter") desenharFicha(); });
  $("pronto-id").addEventListener("change", ajustarPronto);
  $("pronto-ir").addEventListener("click", executarPronto);
  for (const id of ["livre-a", "livre-b"]) $(id).addEventListener("change", ajustarLivre);
  $("livre-ir").addEventListener("click", executarLivre);
  $("sql-ir").addEventListener("click", executarSql);
  $("sql-texto").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) executarSql(); });

  ajustarCampoFicha();
  ajustarPronto();
  ajustarLivre();
  desenharBases();
  motor(versao);  // começa a carregar em segundo plano
  return { abrirFicha, irPara };
}

/** Atalhos da F.A.Q: "ficha:municipio" | "prontos:<id>" | "livre:<baseA>,<baseB>,<chave>" | "sql". */
function irPara(alvo, sql) {
  const [aba, arg = ""] = alvo.split(":");
  trocarAba(aba);
  if (aba === "ficha" && arg) {
    $("ficha-tipo").value = arg;
    ajustarCampoFicha();
    if (arg === "municipio" && !$("ficha-texto").value) $("ficha-texto").value = catalogo.municipios[0] || "";
    $("ficha-texto").focus();
  } else if (aba === "prontos" && arg) {
    $("pronto-id").value = arg;
    ajustarPronto();
  } else if (aba === "livre" && arg) {
    const [a, b, chave] = arg.split(",");
    $("livre-a").value = a;
    $("livre-b").value = b;
    ajustarLivre();
    if (chave) $("livre-chave").value = chave;
    $("livre-modo").value = "resumo";
  } else if (aba === "sql") {
    if (sql) $("sql-texto").value = sql.trim();
    $("sql-texto").focus();
  }
}
