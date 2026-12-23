// Testes das funções puras do site. Rodados pelo pytest (tests/test_site.py).
import assert from "node:assert/strict";
import { aplicarMacros, tipoColuna, cnpjFmt, montarSqlLivre, rotulo, formatarTexto, plural } from "../../site/util.js";

// mesmas expectativas de tests/test_exportar.py::test_macros (paridade JS x Python)
assert.equal(aplicarMacros("WHERE {{dep:x}}"), "WHERE TRUE");
assert.equal(aplicarMacros("WHERE {{dep:x}}", { dep: "310" }), "WHERE x = '310'");
assert.equal(aplicarMacros("WHERE {{dep:x}}", { dep: "1' OR '1'='1" }), "WHERE FALSE");
assert.equal(aplicarMacros("{{cnpj:c}}", { cnpj: "31.428.678/0001-01" }), "c = '31428678000101'");
assert.equal(aplicarMacros("{{ano:a}}", { ano: "2026; DROP" }), "TRUE");
assert.ok(aplicarMacros("{{mun:m}}", { mun: "D'Ávila" }).includes("''"));

const tipos = { valor_emendas: "moeda", emendas_pagas: "moeda", emendas: "numero", "emendas.ano": "cru",
  ano_eleicao: "cru", linhas_contratos: "numero", vencimentos_total: "moeda", faltas: "numero" };
for (const [c, esperado] of Object.entries(tipos)) assert.equal(tipoColuna(c), esperado, c);

assert.equal(cnpjFmt("31428678000101"), "31.428.678/0001-01");

// resumo por CNPJ usa o nome da empresa, não o do deputado
const emendas = { id: "emendas", chaves: { cnpj: "beneficiario_doc", deputado: "deputado_id" }, colunas: ["id", "deputado", "beneficiario_doc", "beneficiario_nome"] };
const contratos = { id: "contratos", chaves: { cnpj: "fornecedor_doc" }, colunas: ["id", "fornecedor_doc", "fornecedor_nome"] };
const sql = montarSqlLivre(emendas, contratos, "cnpj", "resumo", "");
assert.ok(sql.includes("any_value(a.beneficiario_nome)") && !sql.includes("any_value(a.deputado)"), sql);
// rótulos, datas e plural das tabelas
assert.equal(rotulo("ano_eleicao"), "Eleição");
assert.equal(rotulo("doacoes"), "Doações");
assert.equal(rotulo("emendas.beneficiario_nome"), "Beneficiário (emendas)");
assert.equal(rotulo("linhas_contratos"), "Registros em contratos");
assert.equal(rotulo("total_por_municipio"), "Total por município");
assert.equal(formatarTexto("data_assinatura", "2026-09-22"), "22/09/2026");
assert.equal(formatarTexto("competencia", "2026-11"), "11/2026");
assert.equal(formatarTexto("objeto", "2026-11 obra"), "2026-11 obra");
assert.equal(formatarTexto("severidade", "atencao"), "Atenção");
assert.equal(plural(1, "linha", "linhas"), "1 linha");
assert.equal(plural(6, "linha", "linhas"), "6 linhas");
console.log("ok");
