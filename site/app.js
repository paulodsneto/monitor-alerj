// Página de alertas. Carrega só JSON (meta + alertas); o motor de consulta (DuckDB-WASM)
// é carregado sob demanda quando o modal abre.
import { el, num, dataHora, diaMes, cnpjFmt, ehUrl } from "./util.js";

const ROTULO_SEV = { alta: "Alta", atencao: "Atenção", info: "Informativo" };
const ORDEM_SEV = { alta: 0, atencao: 1, info: 2 };
const POR_PAGINA = 40;
const ROTULO_EV = {
  emenda: "Emenda", cnpj: "CNPJ", sancao: "Sanção", cadastro: "Cadastro", fundamento: "Fundamento", situacao: "Situação",
  abertura: "Abertura do CNPJ", ano_eleicao: "Eleição", valor_campanha: "Valor na campanha", contrato: "Contrato",
  origem: "Origem", esfera: "Esfera", valor: "Valor", processo: "Processo", ano: "Ano", total: "Total do deputado no ano",
  endereco: "Endereço", municipio: "Município", cnpjs: "CNPJs", competencia: "Mês", faltas: "Faltas", url: "Fonte",
  url_emenda: "Fonte da emenda", contratos: "Contratos", primeiro_contrato: "Primeiro contrato",
  processos: "Processos", socio: "Sócio", doc_mascarado: "Documento (parcial)", servidor: "Servidor", cargo: "Cargo",
  valor_doado: "Valor doado", fornecedor: "Fornecedor", doc: "Documento",
};

const estado = { meta: null, alertas: [], filtrados: [], pagina: 1, consulta: null };
const $ = (id) => document.getElementById(id);

async function carregar() {
  const v = Date.now().toString(36);  // fura cache de CDN para os JSON pequenos
  const [meta, alertas] = await Promise.all([
    fetch(`dados/meta.json?v=${v}`).then((r) => r.json()),
    fetch(`dados/alertas.json?v=${v}`).then((r) => r.json()),
  ]);
  estado.meta = meta;
  estado.alertas = alertas;
  $("atualizado").textContent = `Atualizado em ${diaMes(meta.atualizado_em)}`;
  $("atualizado").title = `Última atualização: ${dataHora(meta.atualizado_em)} (horário de Brasília)`;
  montarCartoes();
  montarFiltros();
  montarRodape();
  lerFiltrosDaUrl();
  aplicar();
  // link direto para uma ficha: ?ficha=cnpj:00000000000000 | deputado:310 | municipio:NITEROI
  const ficha = new URLSearchParams(location.search).get("ficha");
  const m = ficha && ficha.match(/^(cnpj|deputado|municipio):(.+)$/);
  if (m) abrirConsulta({ tipo: m[1], valor: m[2] });
}

function montarCartoes() {
  const a = estado.alertas;
  const deps = new Set(a.map((x) => x.deputado_id).filter(Boolean));
  // cartão = botão: filtra a lista (severidade) ou abre um painel (deputados, revisão)
  const c = (cls, v, l, acao, painel) => el("button", {
    class: `cartao ${cls}`, type: "button", "data-acao": acao, "aria-expanded": painel ? "false" : null,
    "aria-controls": painel ? "painel-cartao" : null, onclick: () => acaoCartao(acao),
  }, el("div", { class: "v", text: num(v) }), el("div", { class: "l", text: l }),
     el("div", { class: "dica", text: painel ? "ver lista" : "filtrar" }));
  $("cartoes").replaceChildren(
    c("", a.length, "alertas publicados", "todos"),
    c("alta", a.filter((x) => x.severidade === "alta").length, "severidade alta", "sev:alta"),
    c("atencao", a.filter((x) => x.severidade === "atencao").length, "atenção", "sev:atencao"),
    c("info", a.filter((x) => x.severidade === "info").length, "informativos", "sev:info"),
    c("", deps.size, "deputados com algum alerta", "deputados", true),
    c("revisao", estado.meta.alertas_em_revisao, "aguardando revisão humana (não publicados)", "revisao", true),
  );
}

let painelAberto = null;
function acaoCartao(acao) {
  if (acao === "todos" || acao.startsWith("sev:")) {
    for (const id of ["f-texto", "f-regra", "f-dep", "f-partido"]) $(id).value = "";
    $("f-sev").value = acao === "todos" ? "" : acao.slice(4);
    estado.pagina = 1;
    aplicar();
    fecharPainel();
    $("contagem").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  if (painelAberto === acao) { fecharPainel(); return; }
  painelAberto = acao;
  for (const b of document.querySelectorAll(".cartao[aria-expanded]")) b.setAttribute("aria-expanded", String(b.dataset.acao === acao));
  $("painel-cartao").replaceChildren(acao === "deputados" ? painelDeputados() : painelRevisao());
  $("painel-cartao").hidden = false;
}

function fecharPainel() {
  painelAberto = null;
  $("painel-cartao").hidden = true;
  for (const b of document.querySelectorAll(".cartao[aria-expanded]")) b.setAttribute("aria-expanded", "false");
}

function cabecalhoPainel(titulo, sub) {
  return el("div", { class: "painel-cab" },
    el("div", {}, el("h2", { text: titulo }), sub ? el("p", { class: "pequeno", text: sub }) : null),
    el("button", { class: "btn peq", type: "button", text: "Fechar", onclick: fecharPainel }));
}

function painelDeputados() {
  const por = new Map();
  for (const a of estado.alertas) {
    if (!a.deputado_id) continue;
    const d = por.get(a.deputado_id) || { id: a.deputado_id, nome: a.deputado || a.deputado_id, partido: a.partido, alta: 0, atencao: 0, info: 0, total: 0 };
    d[a.severidade] += 1; d.total += 1;
    por.set(a.deputado_id, d);
  }
  const lista = [...por.values()].sort((x, y) => y.alta - x.alta || y.atencao - x.atencao || y.total - x.total || x.nome.localeCompare(y.nome));
  const filtrar = (id) => {
    for (const f of ["f-texto", "f-sev", "f-regra", "f-partido"]) $(f).value = "";
    $("f-dep").value = id;
    estado.pagina = 1;
    aplicar();
    $("contagem").scrollIntoView({ behavior: "smooth", block: "start" });
  };
  return el("div", {},
    cabecalhoPainel(`${num(lista.length)} deputados com algum alerta publicado`, "Clique num deputado para ver os alertas dele na lista abaixo."),
    el("div", { class: "tabela-wrap" }, el("table", { class: "res" },
      el("thead", {}, el("tr", {}, ["Deputado", "Partido", "Alta", "Atenção", "Informativos", "Total", ""].map((t, i) => el("th", { text: t, class: i >= 2 && i <= 5 ? "n" : null })))),
      el("tbody", {}, lista.map((d) => el("tr", {},
        el("td", {}, el("button", { class: "link-cnpj", type: "button", text: d.nome, onclick: () => filtrar(d.id) })),
        el("td", { text: d.partido || "" }),
        el("td", { class: "n", text: num(d.alta), style: d.alta ? "color:var(--alta);font-weight:600" : null }),
        el("td", { class: "n", text: num(d.atencao) }), el("td", { class: "n", text: num(d.info) }),
        el("td", { class: "n", text: num(d.total) }),
        el("td", {}, el("button", { class: "btn peq", type: "button", text: "Ficha", onclick: () => abrirConsulta({ tipo: "deputado", valor: d.id }) }))))))));
}

function painelRevisao() {
  const fila = estado.meta.revisao_por_regra || [];
  const total = estado.meta.alertas_em_revisao;
  const corpo = fila.length ? el("div", { class: "fila" }, fila.map((r) => el("article", { class: `fila-item ${r.severidade}` },
    el("div", { class: "fila-cab" },
      el("span", { class: `sev ${r.severidade}`, text: ROTULO_SEV[r.severidade] || r.severidade }),
      el("h3", { text: r.descricao }),
      el("span", { class: "fila-n", text: `${num(r.na_fila + r.em_analise)} aguardando` })),
    el("p", {}, el("b", { text: "Por que aguarda revisão: " }), r.motivo || "Regra que depende de conferência humana."),
    el("p", { class: "pequeno", text: `${num(r.na_fila)} na fila, ${num(r.em_analise)} em análise · mais antigo desde ${dataHora(r.desde)}` }),
    el("button", { class: "link-cnpj pequeno", type: "button", text: "Como esta regra funciona", onclick: () => abrirRegraNaFaq(r.regra) }))))
    : el("p", { class: "vazio", text: "Nenhum alerta aguardando revisão." });
  return el("div", {},
    cabecalhoPainel(`${num(total)} alertas aguardando revisão humana`,
      "Estes alertas vêm de regras que comparam nomes de pessoas e podem confundir homônimos. Até a conferência, deputado e detalhes não são exibidos. Depois dela, o alerta é publicado com o selo \"revisado por pessoa\" ou descartado."),
    corpo);
}

function opcoes(select, valores) {
  for (const [v, rotulo] of valores) select.append(el("option", { value: v, text: rotulo }));
}

function montarFiltros() {
  const a = estado.alertas;
  const regras = new Map(estado.meta.regras.map((r) => [r.codigo, r.descricao]));
  const usadas = [...new Set(a.map((x) => x.regra))];
  opcoes($("f-regra"), usadas.map((r) => [r, regras.get(r) || r]).sort((x, y) => x[1].localeCompare(y[1])));
  const deps = new Map();
  for (const x of a) if (x.deputado_id) deps.set(x.deputado_id, x.deputado || x.deputado_id);
  opcoes($("f-dep"), [...deps].sort((x, y) => x[1].localeCompare(y[1])));
  opcoes($("f-partido"), [...new Set(a.map((x) => x.partido).filter(Boolean))].sort().map((p) => [p, p]));
  for (const id of ["f-sev", "f-regra", "f-dep", "f-partido", "f-ordem"]) $(id).addEventListener("change", () => { estado.pagina = 1; aplicar(); });
  let t;
  $("f-texto").addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { estado.pagina = 1; aplicar(); }, 200); });
  $("mais").addEventListener("click", () => { estado.pagina += 1; desenhar(); });
}

function normal(s) {
  return String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function aplicar() {
  const f = { sev: $("f-sev").value, regra: $("f-regra").value, dep: $("f-dep").value, partido: $("f-partido").value };
  const termos = normal($("f-texto").value).split(/\s+/).filter(Boolean);
  let r = estado.alertas.filter((a) =>
    (!f.sev || a.severidade === f.sev) && (!f.regra || a.regra === f.regra) &&
    (!f.dep || a.deputado_id === f.dep) && (!f.partido || a.partido === f.partido));
  if (termos.length) {
    r = r.filter((a) => {
      const txt = normal([a.titulo, a.detalhe, a.deputado, a.partido, a.regra_descricao, JSON.stringify(a.evidencia)].join(" "));
      return termos.every((t) => txt.includes(t.replace(/\D/g, "").length >= 8 ? t.replace(/\D/g, "") : t));
    });
  }
  const ordem = $("f-ordem").value;
  r.sort((x, y) =>
    ordem === "recente" ? y.primeiro_em.localeCompare(x.primeiro_em)
      : ordem === "deputado" ? String(x.deputado || "~").localeCompare(String(y.deputado || "~"))
        : (ORDEM_SEV[x.severidade] - ORDEM_SEV[y.severidade]) || y.primeiro_em.localeCompare(x.primeiro_em));
  estado.filtrados = r;
  gravarFiltrosNaUrl();
  desenhar();
}

function desenhar() {
  const r = estado.filtrados;
  const visiveis = r.slice(0, estado.pagina * POR_PAGINA);
  $("contagem").textContent = `${num(r.length)} alerta(s) com os filtros atuais`;
  $("lista").replaceChildren(...(visiveis.length ? visiveis.map(cartaoAlerta) : [el("div", { class: "vazio", text: "Nenhum alerta com esses filtros." })]));
  $("mais").hidden = visiveis.length >= r.length;
}

function cartaoAlerta(a) {
  const ev = a.evidencia || {};
  const itens = Object.entries(ev).filter(([, v]) => v !== null && v !== "" && v !== undefined);
  const dl = el("dl", { class: "ev" }, itens.flatMap(([k, v]) => {
    let dd;
    if (ehUrl(v)) dd = el("dd", {}, el("a", { href: v, target: "_blank", rel: "noopener noreferrer", text: v }));
    else if (k === "cnpj") dd = el("dd", { text: cnpjFmt(v) });
    else if (typeof v === "number" && /valor|total/.test(k)) dd = el("dd", { text: v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" }) });
    else dd = el("dd", { text: String(v) });
    return [el("dt", { text: ROTULO_EV[k] || k }), dd];
  }));
  const acoes = el("div", { class: "acoes" },
    ev.cnpj ? el("button", { class: "btn peq", type: "button", text: `Investigar CNPJ ${cnpjFmt(ev.cnpj)}`, onclick: () => abrirConsulta({ tipo: "cnpj", valor: ev.cnpj }) }) : null,
    a.deputado_id ? el("button", { class: "btn peq", type: "button", text: `Ficha de ${a.deputado || "deputado"}`, onclick: () => abrirConsulta({ tipo: "deputado", valor: a.deputado_id }) }) : null,
  );
  return el("article", { class: `alerta ${a.severidade}` },
    el("div", { class: "alerta-cab" },
      el("span", { class: `sev ${a.severidade}`, text: ROTULO_SEV[a.severidade] || a.severidade }),
      el("h3", { text: a.titulo }),
      a.revisado ? el("span", { class: "selo", text: "revisado por pessoa" }) : null),
    el("div", { class: "quem", text: `${a.deputado || "Sem deputado vinculado"}${a.partido ? ` (${a.partido})` : ""} · ${a.regra_descricao} · desde ${dataHora(a.primeiro_em)}` }),
    a.detalhe ? el("p", { class: "detalhe", text: a.detalhe }) : null,
    el("details", {},
      el("summary", { text: "Evidência e como verificar" }),
      dl,
      a.como_verificar ? el("p", { class: "pequeno", text: `Como verificar: ${a.como_verificar}` }) : null,
      el("button", { class: "link-cnpj pequeno", type: "button", text: "Como esta regra funciona", onclick: () => abrirRegraNaFaq(a.regra) })),
    acoes);
}

function montarRodape() {
  const m = estado.meta;
  $("regras").replaceChildren(el("table", { class: "res" },
    el("thead", {}, el("tr", {}, ["Regra", "Severidade", "Publicação", "Como verificar"].map((t) => el("th", { text: t })))),
    el("tbody", {}, m.regras.map((r) => el("tr", {},
      el("td", { text: r.descricao }), el("td", {}, el("span", { class: `sev ${r.severidade}`, text: ROTULO_SEV[r.severidade] })),
      el("td", { text: r.publicacao === "automatica" ? "automática" : "com revisão" }), el("td", { class: "pequeno", text: r.como_verificar || "" }))))));
  $("fontes").replaceChildren(el("table", { class: "res" },
    el("thead", {}, el("tr", {}, ["Fonte", "Última coleta", "Status", "Registros"].map((t) => el("th", { text: t })))),
    el("tbody", {}, m.fontes.map((f) => el("tr", {},
      el("td", { text: f.coletor }), el("td", { text: dataHora(f.fim) }),
      el("td", { text: f.status, style: f.status === "erro" ? "color:var(--alta);font-weight:600" : null }), el("td", { class: "n", text: num(f.registros) }))))));
  $("lacunas").replaceChildren(...m.lacunas.map((l) => el("li", { text: l })));
}

// filtros na URL: links compartilháveis (ex.: ?dep=310&sev=alta)
const MAPA_URL = { q: "f-texto", sev: "f-sev", regra: "f-regra", dep: "f-dep", partido: "f-partido", ordem: "f-ordem" };
function lerFiltrosDaUrl() {
  const p = new URLSearchParams(location.search);
  for (const [k, id] of Object.entries(MAPA_URL)) if (p.has(k)) $(id).value = p.get(k);
}
function gravarFiltrosNaUrl() {
  const p = new URLSearchParams();
  for (const [k, id] of Object.entries(MAPA_URL)) if ($(id).value && !(k === "ordem" && $(id).value === "sev")) p.set(k, $(id).value);
  const ficha = new URLSearchParams(location.search).get("ficha");
  if (ficha) p.set("ficha", ficha);
  history.replaceState(null, "", p.toString() ? `?${p}` : location.pathname);
}

async function abrirConsulta(alvo) {
  const dlg = $("consulta");
  if (!dlg.open) dlg.showModal();
  if (!estado.consulta) {
    const mod = await import("./consulta.js");
    estado.consulta = await mod.iniciar({ versao: estado.meta.atualizado_em });
  }
  if (alvo) estado.consulta.abrirFicha(alvo.tipo, alvo.valor);
}

// --- tema: claro | escuro | sistema (guardado no navegador) ---------------------------
function aplicarTema(tema) {
  document.documentElement.dataset.tema = tema;
  for (const b of document.querySelectorAll(".tema button")) b.setAttribute("aria-pressed", String(b.dataset.tema === tema));
  try { localStorage.setItem("tema", tema); } catch { /* navegação privada: só não persiste */ }
}
for (const b of document.querySelectorAll(".tema button")) b.addEventListener("click", () => aplicarTema(b.dataset.tema));
aplicarTema(document.documentElement.dataset.tema || "sistema");

// --- F.A.Q -----------------------------------------------------------------------------
// sinal de atenção no botão de ajuda: some depois que a pessoa abre a F.A.Q pela primeira vez
function marcarFaqVista() {
  $("abrir-faq").classList.add("faq-visto");
  try { localStorage.setItem("faqVisto", "1"); } catch { /* navegação privada */ }
}
try { if (localStorage.getItem("faqVisto")) $("abrir-faq").classList.add("faq-visto"); } catch { /* idem */ }
$("abrir-faq").addEventListener("click", () => { marcarFaqVista(); $("faq").showModal(); });
$("fechar-faq").addEventListener("click", () => $("faq").close());
$("faq").addEventListener("click", (e) => { if (e.target === $("faq")) $("faq").close(); });
$("faq-filtro").addEventListener("input", () => {
  const termos = normal($("faq-filtro").value).split(/\s+/).filter(Boolean);
  let visiveis = 0;
  for (const d of $("faq-corpo").querySelectorAll("details")) {
    const ok = termos.every((t) => normal(d.textContent).includes(t));
    d.hidden = !ok;
    d.open = ok && termos.length > 0;
    visiveis += ok;
  }
  // títulos de seção somem quando nenhuma pergunta da seção casa
  for (const h of $("faq-corpo").querySelectorAll("h3")) {
    let n = h.nextElementSibling, algum = false;
    while (n && n.tagName !== "H3") { if (n.tagName === "DETAILS" && !n.hidden) algum = true; n = n.nextElementSibling; }
    h.hidden = !algum;
  }
  $("faq-corpo").querySelector(".sem-resultado")?.remove();
  if (!visiveis) $("faq-corpo").append(el("p", { class: "sem-resultado", text: "Nenhuma pergunta encontrada. Tente outra palavra." }));
});
// abre a F.A.Q direto na explicação da regra que gerou o alerta
function abrirRegraNaFaq(codigo) {
  const filtro = $("faq-filtro");
  if (filtro.value) { filtro.value = ""; filtro.dispatchEvent(new Event("input")); }
  const alvo = $("faq-corpo").querySelector(`details[data-regra="${CSS.escape(codigo)}"]`);
  marcarFaqVista();
  $("faq").showModal();
  if (alvo) {
    for (const d of $("faq-corpo").querySelectorAll("details[open]")) d.open = false;
    alvo.open = true;
    alvo.scrollIntoView({ block: "start" });
    alvo.querySelector("summary").focus();
  }
}

// "Experimentar": fecha a F.A.Q e abre a consulta já no ponto do exemplo
for (const b of document.querySelectorAll("[data-experimentar]")) {
  b.addEventListener("click", async () => {
    $("faq").close();
    await abrirConsulta();
    estado.consulta.irPara(b.dataset.experimentar);
  });
}
// exemplos de SQL da F.A.Q: clique leva o texto para a aba SQL
for (const pre of document.querySelectorAll("#faq pre[data-sql]")) {
  pre.title = "Clique para usar esta consulta na aba SQL";
  pre.style.cursor = "pointer";
  pre.addEventListener("click", async () => {
    $("faq").close();
    await abrirConsulta();
    estado.consulta.irPara("sql", pre.textContent);
  });
}

$("abrir-consulta").addEventListener("click", () => abrirConsulta());
$("fechar-consulta").addEventListener("click", () => $("consulta").close());
$("consulta").addEventListener("click", (e) => { if (e.target === $("consulta")) $("consulta").close(); });

carregar().catch((e) => {
  $("lista").replaceChildren(el("div", { class: "vazio", text: `Não foi possível carregar os dados (${e.message}).` }));
  $("atualizado").textContent = "dados indisponíveis";
});
