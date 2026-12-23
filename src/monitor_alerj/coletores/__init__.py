"""Registro dos coletores. A ordem de execução respeita `depende_de`."""
from __future__ import annotations

from .alerj_deputados import AlerjDeputados
from .alerj_transparencia import AlerjContratos, AlerjServidoresGabinete
from .alerj_plenario import AlerjFaltas, AlerjPauta
from .alerj_legislativo import AlerjLeis, AlerjProposicoes, AlerjProposicoesDetalhe
from .emendas_cgpof import EmendasCgpof
from .emendas_redeplan import EmendasRedeplan
from .externos import CguSancoes, Cnpj, Doerj
from .tse import Tse, TseContas
from .tcerj import TceRjContratosEstado, TceRjContratosMunicipio, TceRjEmpenhoEstado

_TODOS = [
    AlerjDeputados(),
    EmendasCgpof(),
    AlerjProposicoes(),
    AlerjProposicoesDetalhe(),
    AlerjLeis(),
    AlerjFaltas(),
    AlerjPauta(),
    AlerjServidoresGabinete(),
    AlerjContratos(),
    EmendasRedeplan(),
    Tse(),
    TseContas(),
    TceRjContratosEstado(),
    TceRjContratosMunicipio(),
    TceRjEmpenhoEstado(),
    Doerj(),
    CguSancoes(),
    Cnpj(),
]
REGISTRO = {c.nome: c for c in _TODOS}
