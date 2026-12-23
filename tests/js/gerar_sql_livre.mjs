// Gera o SQL de todas as combinações do "Cruzar bases" para o teste Python executar no DuckDB.
import { readFileSync } from "node:fs";
import { montarSqlLivre } from "../../site/util.js";

const cat = JSON.parse(readFileSync(process.argv[2], "utf8"));
const dep = cat.deputados[0].id;
const out = [];
for (const a of cat.datasets) for (const b of cat.datasets) {
  if (a.id === b.id) continue;
  for (const k of Object.keys(a.chaves).filter((x) => x in b.chaves)) {
    for (const modo of ["resumo", "linhas"]) out.push({ par: `${a.id}x${b.id}:${k}:${modo}`, sql: montarSqlLivre(a, b, k, modo, dep) });
  }
}
console.log(JSON.stringify(out));
