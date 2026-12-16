#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Série salarial do coorte — a casca que busca o dado e chama o núcleo.

A conta mora em `egressos_core.salarios`, que é pura e testável. Aqui ficam as três coisas que
ela não faz: ler os CSVs de ~150 MB do Stack Overflow, resolver caminho de arquivo, e gravar.

Antes, este arquivo era 230 linhas que **só funcionavam com `cwd=data/`**: ele abria
`../alunos.json` e escrevia `consolidado.json` por caminho relativo. Rodar de qualquer outro
diretório produzia `FileNotFoundError` — ou, pior, gravava o consolidado no lugar errado. Agora
os dois passam pelo catálogo (`egressos_core.dados`), e a etapa roda de onde for chamada.

A porta que o núcleo recebe é `amostra(edicao, trilha, exp)`: devolve os quantis anuais em US$
da edição pedida, ou `None` quando há menos de cinco respondentes. Do lado de cá dela mora o
pandas; do lado de lá, a fixture de três linhas que a suíte usa.

Uso:  python pipeline/compute_all.py     (de qualquer diretório)
"""
from __future__ import annotations

import json
import sys

import pandas as pd

import so_dataset
from egressos_core import anonimizacao, dados, deflator, especializacao, fontes, salarios
from egressos_core.deflator import Competencia

# Edições do survey que o modelo usa. A tabela de nomes de coluna NÃO está aqui: ela mudou três
# vezes entre 2018 e 2025 e mora em `egressos_core.fontes`.
PRIMEIRA_EDICAO = 2018

# Edição usada como referência de mercado — para o ano corrente e para todo ano posterior a ela.
#
# Por que NÃO é a edição mais recente disponível — as duas exclusões têm motivos diferentes:
#
# * 2025 está fora por falta de COLUNA: removeu YearsCodePro, que é como este modelo casa a
#   experiência do egresso com a do mercado. WorkExp e YearsCode medem outra população.
# * 2024 está fora por AMOSTRA, e isso foi medido. Incorporá-la derrubaria a mediana do coorte
#   em 2026 de R$ 17.073 para R$ 14.413 (-15,6%). A queda vem da fonte, não do mercado: a
#   subamostra brasileira caiu de 852 para 474 respondentes, e a variação por faixa de
#   experiência ficou -23%, -3%, -31%, -17%, +3%, -0,1% — mercado não cai 31% aos 10 anos de
#   carreira e fica estável aos 13. A Pesquisa Código Fonte, fonte brasileira independente com
#   17.046 respostas, mostra -2,2% em pleno e -3,0% em sênior no mesmo período.
#
# Trocar esta constante muda o número central do estudo. Ver specs/004-vigia-fontes-anuais/
# research.md, D6 e D11 (a coluna que sumiu) e D14 (o cruzamento).
EDICAO_MERCADO = 2023

MIN_PARA_PUBLICAR = 5       # abaixo disso não há mediana de mercado para o ponto
MIN_ANTES_DE_ALARGAR = 8    # abaixo disso, a faixa de experiência abre de ±1 para ±2

SOFTWARE = ["back-end", "front-end", "full-stack", "back end", "front end", "full stack",
            "mobile developer", "developer, mobile"]
DADOS_ = ["data scientist", "machine learning", "data or business analyst", "engineer, data",
          "data engineer", "business analyst"]

_cache: dict[int, pd.DataFrame] = {}


def edicao_em_disco(ano: int) -> pd.DataFrame:
    """Respondentes brasileiros de uma edição, já filtrados e com uma linha por DevType."""
    if ano in _cache:
        return _cache[ano]
    colunas = fontes.colunas_exigidas(ano)
    sal, exp = colunas["remuneracao"], colunas["experiencia"]
    df = pd.read_csv(so_dataset.caminho_da_edicao(ano),
                     usecols=["Country", "DevType", exp, sal], low_memory=False)
    df = df[(df.Country == "Brazil") & df[sal].notna()]
    df = df[df[sal].between(3000, 500000)]
    df = df.assign(DevType=df.DevType.astype(str).str.lower().str.split(";")).explode("DevType")
    df["DevType"] = df.DevType.str.strip()
    # 2018 traz a experiência em faixas de texto ("9-11 years"), não em número.
    df["_exp"] = None if ano == 2018 else pd.to_numeric(
        df[exp].replace({"Less than 1 year": "0", "More than 50 years": "51"}), errors="coerce")
    df["_expraw"] = df[exp].astype(str).str.strip()
    df["_sal"] = df[sal]
    _cache[ano] = df
    return df


def _faixa_de_2018(exp: int) -> str:
    for lo, hi, rotulo in [(0, 2, "0-2 years"), (3, 5, "3-5 years"), (6, 8, "6-8 years"),
                           (9, 11, "9-11 years"), (12, 14, "12-14 years"), (15, 17, "15-17 years")]:
        if lo <= exp <= hi:
            return rotulo
    return "18-20 years"


def _recorte(df, trilha: str, exp: int, edicao: int):
    palavras = SOFTWARE if trilha == "Software" else DADOS_
    m = df[df.DevType.str.contains("|".join(palavras), na=False, regex=True)]
    if edicao == 2018:
        return m[m._expraw == _faixa_de_2018(exp)]
    achado = m[(m._exp >= max(0, exp - 1)) & (m._exp <= exp + 1)]
    if len(achado) < MIN_ANTES_DE_ALARGAR:
        achado = m[(m._exp >= max(0, exp - 2)) & (m._exp <= exp + 2)]
    return achado


def amostra(edicao: int, trilha: str, exp: int):
    """Porta do núcleo: quantis anuais em US$, ou None se a amostra é pequena demais."""
    s = _recorte(edicao_em_disco(edicao), trilha, exp, edicao)._sal
    if len(s) < MIN_PARA_PUBLICAR:
        return None
    return {"n": int(len(s)), "p25": s.quantile(.25), "med": s.median(), "p75": s.quantile(.75)}


def mercado_hoje_factory(cambio_base: float):
    """O que o mercado paga HOJE para (trilha, experiência), em R$/mês do ano-base."""
    def mercado_hoje(trilha: str, exp: int):
        s = _recorte(edicao_em_disco(EDICAO_MERCADO), trilha, exp, EDICAO_MERCADO)._sal
        return round(s.median() * cambio_base / 12) if len(s) >= MIN_PARA_PUBLICAR else None
    return mercado_hoje


def motivos_fora_da_renda(pulados: list[tuple[str, str]], alunos: list, mes: str) -> list[str]:
    """As linhas impressas sobre quem fica fora do modelo de renda: uma por pulado, como sempre.

    Havendo quem não tem emprego atual, vêm também os dois motivos, só em contagens: sem série de mercado
    (carreira só em gestão de produto) e sem emprego atual (não é o mesmo motivo, nem a mesma lista)."""
    linhas = [f"  [skip perfil {rotulo}] {ident}: sem série de mercado" for rotulo, ident in pulados]
    sem_emprego = especializacao.contagens(alunos, mes).get("sem_emprego_atual", 0)
    if sem_emprego:
        linhas += [f"  fora da renda: {len(pulados)} sem série de mercado (gestão de produto)",
                   f"  fora da renda: {sem_emprego} sem emprego atual"]
    return linhas


def executar(*, hoje: Competencia) -> dict:
    """Recalcula e grava `consolidado.json`. Devolve o que gravou.

    `hoje` só entra na contagem de quem está sem emprego atual, que é impressa: o ano-base da conta vem de
    `salario_minimo`, e a edição de mercado é constante declarada (`EDICAO_MERCADO`). Ver o contrato das etapas.

    Sem os CSVs do Stack Overflow — que não são versionados, ~150 MB por edição —, o
    consolidado já commitado continua válido e é o que volta: o survey é anual, e quem detecta
    edição nova é `pipeline/vigia_fontes.py`. A degradação é da ETAPA, não do domínio: o núcleo
    não sabe que existe arquivo.
    """
    # A guarda vem antes de tudo: cadastro e ordem de anonimização têm de concordar, ou o rótulo mente.
    cadastro = dados.cadastro()["alunos"]
    ordem = dados.ordem_de_anonimizacao({"alunos": cadastro})

    faltando = [a for a in range(PRIMEIRA_EDICAO, EDICAO_MERCADO + 1)
                if not so_dataset.caminho_da_edicao(a).exists()]
    if faltando:
        if dados.caminho("consolidado").exists():
            print(f"  CSVs do Stack Overflow ausentes {faltando} — mantendo consolidado.json "
                  "versionado")
            return dados.ler("consolidado")
        raise FileNotFoundError(
            f"faltam os CSVs {faltando} e não há consolidado.json versionado — obtenha as "
            "edições com `python pipeline/so_dataset.py --edicao <ano>` (verifica o sha256 "
            "da origem)")

    series = dados.ler("salario_minimo")
    sm = {int(k): v for k, v in series["sm_por_ano"].items()}
    fx = {int(k): v for k, v in series["cambio_por_ano"].items()}
    ipca = {int(k): v for k, v in series["deflator_ipca_por_ano"].items()}

    consolidado, pulados = salarios.consolidar(
        cadastro, amostra, mercado_hoje_factory(fx[max(fx)]),
        ordem=ordem, rotulos=anonimizacao.rotulos(ordem),
        cambio_por_ano=fx, deflator_por_ano=ipca, salario_minimo_por_ano=sm,
        primeira_edicao=PRIMEIRA_EDICAO, ultima_edicao=EDICAO_MERCADO)

    for linha in motivos_fora_da_renda(pulados, cadastro, especializacao.mes_da_competencia(hoje)):
        print(linha)

    # A regra, e a consequência dela — no artefato, porque é ele que a página lê. Os anos são
    # derivados: se a edição de referência avançar, o texto acompanha em vez de mentir.
    ano_base = max(ipca)
    congelados = [a for a in sorted(fx) if EDICAO_MERCADO < a <= ano_base]
    variacao = (max(fx[a] for a in congelados) / min(fx[a] for a in congelados) - 1) * 100 \
        if congelados else 0.0
    consolidado["nota_cambio"] = (
        "Cada ano usa o câmbio DAQUELE ano — nunca uma taxa única aplicada à série. "
        f"Consequência de {congelados[0]} em diante: a edição do survey está congelada na de "
        f"{EDICAO_MERCADO}, então a variação ano a ano nesses anos carrega o CÂMBIO, e não uma "
        f"mudança de mercado medida. Nesse intervalo o câmbio variou {variacao:.1f}%, e isso "
        "está dentro dos valores."
    ) if congelados else "Cada ano usa o câmbio daquele ano."
    dados.gravar("consolidado", consolidado)
    return consolidado


def _js(itens, chaves):
    return ",".join("{" + ",".join(
        f'{k}:{o[k] if o[k] is not None else "null"}' for k in chaves) + "}" for o in itens)


def main() -> int:
    consolidado = executar(hoje=deflator.data_referencia(dados.ler("ibge_series")))

    print("KPI:", json.dumps(consolidado["kpi"], ensure_ascii=False))
    print("\nPERFIS_JS:")
    for p in consolidado["perfis"]:
        bolsa = p["bolsa"] if p["bolsa"] is not None else "null"
        print(f'  {{perfil:"{p["perfil"]}",trilha:"{p["trilha"]}",'
              f'em_tech:{str(p["em_tech"]).lower()},anos:{p["anos"]},bolsa:{bolsa},'
              f'med_ini:{p["med_ini"]},med_atual:{p["med_atual"]},cresc:{p["cresc"]}}},')
    print("\nAGG_JS:")
    print(_js(consolidado["agregado"], ["exp", "lo", "hi", "med", "n"]))
    print("\nAGG_PV_JS:")
    print(_js(consolidado["pv"], ["exp", "med"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
