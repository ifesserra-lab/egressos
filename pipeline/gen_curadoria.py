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
"""
from __future__ import annotations

import argparse
import sys

from egressos_core import curadoria, dados


def executar(*, hoje) -> dict:  # noqa: ARG001  (não deflaciona nada; `hoje` é o contrato das etapas)
    aplicacao = dados.curadoria_aplicada()
    relatorio = curadoria.relatorio(aplicacao.leitura, aplicacao.resultados)
    dados.gravar("curadoria_relatorio", relatorio)
    dados.gravar("contrato_catalogo", dados.contrato())
    return relatorio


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
        if curadoria.aviso(relatorio):                 # na saída de erro: o resumo da execução não se suja
            print(f"::warning::{curadoria.aviso(relatorio)}", file=sys.stderr)
        return 0
    executar(hoje=None)
    print(f"OK: {dados.caminho('curadoria_relatorio').relative_to(dados.ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
