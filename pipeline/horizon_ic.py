#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Iniciação científica da coorte, a partir dos dados abertos do Horizon (SigPesq).

O Horizon (https://ifesserra-lab.github.io/horizon/download/) publica as orientações do Ifes com
a bolsa de cada uma: programa (PIBIC, PIBITI, PIVIC, PIBIC-JR...), financiador (FAPES, Ifes,
CNPq ou voluntário), valor mensal documentado, período e situação. É a fonte que faltava para
dizer QUEM da coorte passou por iniciação científica — o cadastro só sabia o que a pessoa
escreveu no LinkedIn.

Duas etapas, separadas de propósito:

* ``--baixar`` (à mão, com rede): lê o parquet de orientações do Horizon, cruza por nome com o
  cadastro e grava ``horizon_ic`` — PII, porque liga id de pessoa a bolsa. Precisa de DuckDB, que
  não é dependência do projeto: ``uv run --with duckdb python pipeline/horizon_ic.py --baixar``.
* ``executar`` (no build, sem rede): agrega ``horizon_ic`` em ``bolsas_ic_horizon``, o arquivo
  publicável.

Por que o publicável é SÓ agregado, sem rótulo: o Horizon é público e nomeado. Publicar
"rótulo X teve PIBIC FAPES em 2019" deixaria qualquer pessoa casar o nome do Horizon com o
rótulo — e o rótulo carrega renda estimada em `consolidado`. Renda nunca ao lado de nome.

Cruzar por nome dá homônimo. A regra: nome normalizado igual, ou primeiro e último nome iguais
com o nome do cadastro contido no do Horizon, e candidato único. Os descartes são CURADOS no
dataset privado ``horizon_descartes``, com o motivo. Nunca aqui: este arquivo é copiado para o site
público, e id + fatos da carreira apontariam o rótulo da pessoa.

Uso:  python pipeline/horizon_ic.py              (agrega; de qualquer diretório)
      uv run --with duckdb python pipeline/horizon_ic.py --baixar
"""
from __future__ import annotations

import collections
import json
import re
import sys
import tempfile
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from egressos_core import dados

HORIZON = "https://ifesserra-lab.github.io"
PAGINA_DOWNLOAD = f"{HORIZON}/horizon/download/"

#: Os egressos do fomento FAPES de PROJETO (PRODEST) — cf. `fapes_fomento.ANCORA`. A via de IC
#: soma a eles; quem estiver nas duas não pode ser contado duas vezes.
FAPES_PROJETO_IDS = ["barbosa", "gary", "helen", "marialuiza", "icaro", "tarcisio"]

VOLUNTARIO = "Voluntário"
CANCELADA = "Cancelled"


# ------------------------------------------------------------------ cruzamento (com rede)

def _tokens(nome: str | None) -> list[str]:
    texto = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", " ", texto).split()


def casar(nome: str, indice: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """Nome do cadastro -> (chave no índice do Horizon, como casou). Ambíguo ou ausente: (None, None)."""
    t = _tokens(nome)
    if not t:
        return None, None
    cheio = " ".join(t)
    if cheio in indice:
        return cheio, "exato"
    candidatos = [k for k in indice
                  if k.split()[0] == t[0] and k.split()[-1] == t[-1] and set(t) <= set(k.split())]
    if len(candidatos) == 1:
        return candidatos[0], "parcial"
    return None, None


def bolsas_do_horizon(linhas: Iterable[str | None]) -> list[dict]:
    """Achata a coluna `advisorships` (JSON por linha) nas orientações COM bolsa identificada."""
    saida = []
    for bruto in linhas:
        for o in json.loads(bruto or "[]"):
            f = o.get("fellowship") or {}
            if not f.get("name"):
                continue
            saida.append({
                "pessoa": o.get("person_name"),
                "programa": f["name"],
                "financiador": o.get("provider") or f.get("sponsor_name"),
                "valor_mensal": f.get("value"),
                "ano": o.get("year"),
                "inicio": (o.get("start_date") or "")[:10] or None,
                "fim": (o.get("end_date") or "")[:10] or None,
                "situacao": o.get("status"),
            })
    return saida


def separar_descartes(vinculos: Mapping[str, Any], descartes: Iterable[Mapping[str, str]],
                      ) -> tuple[dict, dict]:
    """(vínculos que ficam, id -> motivo dos que casaram por nome mas são outra pessoa)."""
    motivo = {d["id"]: d["motivo"] for d in descartes}
    return ({i: v for i, v in vinculos.items() if i not in motivo},
            {i: motivo[i] for i in vinculos if i in motivo})


def baixar() -> dict:
    import duckdb  # só aqui: o build não precisa

    with urllib.request.urlopen(PAGINA_DOWNLOAD, timeout=60) as r:
        pagina = r.read().decode("utf-8")
    achado = re.search(r'/horizon/_astro/advisorships_canonical\.[^"]+\.parquet', pagina)
    if not achado:
        raise RuntimeError(f"parquet de orientações não encontrado em {PAGINA_DOWNLOAD}")
    ingestao = re.search(r"Última ingestão\s*(?:<[^>]+>\s*)*([0-9/]{10}(?:,\s*[0-9:]{5})?)", pagina)
    url = HORIZON + achado.group(0)
    with tempfile.TemporaryDirectory() as tmp:
        destino = Path(tmp) / "advisorships.parquet"
        urllib.request.urlretrieve(url, destino)
        linhas = [r[0] for r in duckdb.sql(
            f"select advisorships from read_parquet('{destino}')").fetchall()]
    bolsas = bolsas_do_horizon(linhas)

    indice: dict[str, list[dict]] = collections.defaultdict(list)
    for b in bolsas:
        indice[" ".join(_tokens(b["pessoa"]))].append(b)

    casados = {}
    for aluno in dados.cadastro()["alunos"]:
        chave, como = casar(aluno["nome"], indice)
        if not chave:
            continue
        casados[aluno["id"]] = {
            "casamento": como,
            "bolsas": [{k: v for k, v in b.items() if k != "pessoa"} for b in indice[chave]],
        }
    vinculos, descartados = separar_descartes(casados, dados.ler("horizon_descartes")["descartes"])
    saida = {
        "fonte": PAGINA_DOWNLOAD,
        "arquivo": url,
        "ingestao_horizon": ingestao.group(1) if ingestao else None,
        "regra": "nome normalizado igual, ou primeiro+último nome iguais com o nome do cadastro "
                 "contido no do Horizon e candidato único; descartes curados em data/horizon_descartes.json",
        "valores_documentados": _valores_documentados(bolsas),
        "vinculos": vinculos,
        "descartados": descartados,
    }
    dados.gravar("horizon_ic", saida)
    return saida


def _valores_documentados(bolsas: Sequence[Mapping[str, Any]]) -> list[dict]:
    """Valor mensal MODAL por programa+financiador, na base inteira do Horizon (não só na coorte)."""
    por_par = collections.defaultdict(collections.Counter)
    for b in bolsas:
        if b["financiador"] != VOLUNTARIO and b["valor_mensal"]:
            por_par[(b["programa"], b["financiador"])][b["valor_mensal"]] += 1
    saida = [{"programa": p, "financiador": f, "valor_mensal": c.most_common(1)[0][0],
              "n_bolsas": sum(c.values())}
             for (p, f), c in por_par.items() if sum(c.values()) >= 10]
    return sorted(saida, key=lambda x: (-x["n_bolsas"], x["programa"]))


# ------------------------------------------------------------------ agregado (sem rede)

def _valida(b: Mapping[str, Any]) -> bool:
    return b["situacao"] != CANCELADA


def _remunerada(b: Mapping[str, Any]) -> bool:
    return _valida(b) and b["financiador"] != VOLUNTARIO and bool(b["valor_mensal"])


def montar(*, horizon: Mapping[str, Any], alunos: Sequence[Mapping[str, Any]]) -> dict:
    """Só contagem. Nenhum id, nome ou rótulo sai daqui — ver o docstring do módulo."""
    vinc = horizon["vinculos"]
    por_id = {a["id"]: a for a in alunos}
    ids = [i for i in vinc if i in por_id]
    remunerados = [i for i in ids if any(_remunerada(b) for b in vinc[i]["bolsas"])]

    por_financiador = collections.Counter()
    for i in remunerados:
        for f in {b["financiador"] for b in vinc[i]["bolsas"] if _remunerada(b)}:
            por_financiador[f] += 1
    por_programa = collections.Counter()
    for i in ids:
        for p in {b["programa"] for b in vinc[i]["bolsas"]}:
            por_programa[p] += 1

    fapes_ic = [i for i in ids if any(_remunerada(b) and b["financiador"] == "Fapes"
                                      for b in vinc[i]["bolsas"])]
    fapes_ic_cancelada = [i for i in ids if i not in fapes_ic and any(
        b["financiador"] == "Fapes" for b in vinc[i]["bolsas"])]
    sobreposicao = sorted(set(fapes_ic) & set(FAPES_PROJETO_IDS))

    return {
        "fonte": "Horizon — dados abertos do Ifes (SigPesq), orientações com bolsa",
        "url": horizon["fonte"],
        "ingestao_horizon": horizon.get("ingestao_horizon"),
        "regra_de_cruzamento": "por nome, contra o cadastro de egressos; homônimos descartados à mão",
        "privacidade": "Só contagens. Sem nome, id ou rótulo: o Horizon é público e nomeado, e o "
                       "rótulo carrega renda estimada.",
        "n_coorte": len(alunos),
        "n_com_ic": len(ids),
        "n_com_bolsa_remunerada": len(remunerados),
        "n_so_voluntaria_ou_cancelada": len(ids) - len(remunerados),
        "em_tech": sum(1 for i in ids if por_id[i]["ainda_em_tech"]),
        "por_financiador_remunerada": dict(por_financiador.most_common()),
        "por_programa": dict(por_programa.most_common()),
        "fapes_ic": {
            "egressos_bolsa_concluida_ou_vigente": len(fapes_ic),
            "egressos_so_cancelada": len(fapes_ic_cancelada),
            "sobreposicao_com_fomento_de_projeto": len(sobreposicao),
        },
        "homonimos_descartados": len(horizon.get("descartados", {})),
        "valores_documentados": horizon["valores_documentados"],
    }


def executar(*, hoje: Any) -> dict:   # noqa: ARG001 - fronteira única das etapas
    """`hoje` não é usado: a contagem é histórica e não depende do mês de referência."""
    saida = montar(horizon=dados.ler("horizon_ic"), alunos=dados.cadastro()["alunos"])
    dados.gravar("bolsas_ic_horizon", saida)
    return saida


def main(argv: Sequence[str]) -> int:
    if "--baixar" in argv:
        h = baixar()
        print(f"horizon_ic: {len(h['vinculos'])} egressos casados, "
              f"{len(h['descartados'])} descartados (ingestão {h['ingestao_horizon']})")
    s = executar(hoje=None)
    print(f"IC: {s['n_com_ic']}/{s['n_coorte']} · remunerada {s['n_com_bolsa_remunerada']} "
          f"{s['por_financiador_remunerada']} · em tech {s['em_tech']}/{s['n_com_ic']} · "
          f"FAPES IC {s['fapes_ic']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
