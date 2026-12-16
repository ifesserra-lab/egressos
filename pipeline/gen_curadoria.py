"""Grava data/curadoria_relatorio.json: o que aconteceu com cada correção do research_hub.

As correções chegam em `data/curadoria.json` e são aplicadas em memória por `dados.cadastro()`, a porta
única para o cadastro (spec 014). Esta etapa não aplica nada: lê o resultado da porta e guarda, para cada
operação, só a posição, o identificador, o campo e o resultado (`applied`, `already_matched`, `conflict`,
`invalid`, `missing_record`), mais o estado do arquivo e o SHA-256 dos bytes lidos.

O relatório nunca leva nome, perfil, valor anterior, valor novo, motivo escrito, autor ou data. O hash diz à
suíte se a curadoria atual já foi usada numa geração (tests/curadoria_comum.py). É a primeira etapa do laço.

Uso:
    python pipeline/gen_curadoria.py            grava o relatório e o contrato do catálogo
    python pipeline/gen_curadoria.py --contrato grava só data/contrato_catalogo.json (não toca no relatório)
    python pipeline/gen_curadoria.py --resumo   imprime o resumo da curadoria de agora; não grava nada

Também grava data/especializacoes_relatorio.json (interno, com `id` de pessoa): as especializações em andamento
cujo fim previsto já passou e as sem fim previsto, para a pessoa curadora decidir. O resumo traz só as duas
contagens, nunca `id`, nome, curso, instituição ou data.
"""
from __future__ import annotations

import argparse
import sys

from egressos_core import curadoria, dados, deflator, especializacao


def _competencia_de_agora():
    """A competência da rodada, como as etapas a recebem: o último mês publicado do IPCA."""
    return deflator.data_referencia(dados.ler("ibge_series"))


def _mes(hoje, alunos) -> str | None:
    """`AAAA-MM` da competência. Só é exigida quando alguém não tem emprego atual (é o que diz se venceu)."""
    if hoje is not None:
        return especializacao.mes_da_competencia(hoje)
    if any(especializacao.sem_emprego(a) for a in alunos):
        raise ValueError("a competência (`hoje`) é obrigatória quando há quem não tem emprego atual")
    return None


def executar(*, hoje) -> dict:
    aplicacao = dados.curadoria_aplicada()
    relatorio = curadoria.relatorio(aplicacao.leitura, aplicacao.resultados)
    dados.gravar("curadoria_relatorio", relatorio)
    alunos = aplicacao.cadastro["alunos"]
    dados.gravar("especializacoes_relatorio", especializacao.relatorio(alunos, _mes(hoje, alunos)))
    dados.gravar("contrato_catalogo", dados.contrato())
    return relatorio


def _resumo_das_especializacoes(alunos) -> str:
    """As duas contagens da rodada, e nada mais. A competência só é consultada quando há quem não tem emprego atual."""
    if any(especializacao.sem_emprego(a) for a in alunos):
        rel = especializacao.relatorio(alunos, especializacao.mes_da_competencia(_competencia_de_agora()))
    else:
        rel = {"vencidas": [], "sem_fim_previsto": []}
    return ("\n## Especializações em andamento\n\n"
            f"- Vencidas: {len(rel['vencidas'])}\n- Sem fim previsto: {len(rel['sem_fim_previsto'])}\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--resumo", action="store_true",
                    help="imprime o resumo da curadoria de agora e não grava nada")
    ap.add_argument("--contrato", action="store_true",
                    help="grava só o contrato do catálogo; não toca no relatório")
    args = ap.parse_args(argv)
    if args.contrato:
        dados.gravar("contrato_catalogo", dados.contrato())
        print(f"OK: {dados.caminho('contrato_catalogo').relative_to(dados.ROOT)}")
        return 0
    if args.resumo:
        aplicacao = dados.curadoria_aplicada()
        relatorio = curadoria.relatorio(aplicacao.leitura, aplicacao.resultados)
        print(curadoria.resumo_md(relatorio), end="")
        print(_resumo_das_especializacoes(aplicacao.cadastro["alunos"]), end="")
        if curadoria.aviso(relatorio):                 # na saída de erro: o resumo da execução não se suja
            print(f"::warning::{curadoria.aviso(relatorio)}", file=sys.stderr)
        return 0
    executar(hoje=_competencia_de_agora())
    print(f"OK: {dados.caminho('curadoria_relatorio').relative_to(dados.ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
