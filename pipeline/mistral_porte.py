#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Estima porte/origem/setor das empresas por LLM — a estratégia de ÚLTIMO recurso.

Só nomes de EMPRESA saem daqui para o serviço externo. Nome de egresso, nunca (memória do
projeto, fronteira de privacidade).

Este é o lado caro e não determinístico do par. O barato e determinístico mora em
`egressos_core.empresas` e roda em `pipeline/classify_empresas.py`, sem rede e sem chave. Por
isso, aqui, duas regras:

1. **A regra determinística vem primeiro.** Empresa cujo `headcount_linkedin` já responde o
   porte não é enviada ao modelo — é dado verificado contra estimativa, e gastar chamada nela
   seria pagar para piorar.
2. **A gravação é ADITIVA.** A versão anterior deste arquivo escrevia `empresas_porte.json`
   inteiro com o que o modelo devolvia: rodá-lo apagava headcount, sede, setor e URL
   coletados da company page — semanas de coleta verificada trocadas por estimativa. Agora o
   artefato é lido, os campos do modelo entram marcados com `fonte`, e o que já estava
   verificado permanece.

RESERVA: o lote em que a Mistral falha vai a um Claude barato (`llm_texto.py`, o mesmo padrão de
`sugere_areas_mistral.py`). O campo `fonte` do registro diz quem estimou: "mistral" ou "anthropic".
Empresa que o modelo devolve sem ter sido pedida no lote é descartada (nada de nome inventado).

3. **Correção humana é final.** Registro com `"fonte": "manual"` nunca vai ao modelo, nem com `--refaz`.
4. **Só vai ao modelo quem NÃO tem estimativa.** Em 2026-11-19 a rodada reenviou 129 empresas já estimadas e o
   Haiku, mais conservador, trocou 40 portes conhecidos (dos 50 egressos originais) por "Desconhecida". Agora
   empresa com `porte` já preenchido fica de fora (`--refaz` reestima), e um valor conhecido NUNCA é trocado por
   "Desconhecida"/"?": desconhecido só preenche campo vazio.
5. **A lista é a de hoje.** As empresas vêm de `empresas_aliases.json` (o passo 1, refeito a cada cadastro) somadas
   à `_empresas_lista` antiga; antes só a antiga, e os empregadores dos egressos novos nem eram enviados.

Uso:  python pipeline/mistral_porte.py         (MISTRAL_API_KEY ou credencial Anthropic no .env)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))      # `llm_texto` mora ao lado

import llm_texto  # noqa: E402
from egressos_core import dados, empresas  # noqa: E402

LOTE = 20                                  # 35 cortava a resposta do Haiku no meio (JSONDecodeError)
DESCONHECIDOS = {"desconhecida", "desconhecido", "?", "", "-", "n/a"}


def desconhecido(valor) -> bool:
    """Vazio ou "não sei", em qualquer caixa (o Haiku escreveu "desconhecido" minúsculo em 2026-11-19)."""
    return valor is None or str(valor).strip().lower() in DESCONHECIDOS

SYS = ("Você é analista de mercado de trabalho de tecnologia no Brasil (Espírito Santo). "
       "Para cada EMPRESA da lista (empregadores de egressos de TI), classifique. "
       "porte ∈ {Startup, Scale-up, Média, Grande nacional, Multinacional/BigTech, Setor público, Desconhecida}. "
       "origem ∈ {Nacional, Internacional}. setor = curto (ex.: fintech, consultoria, saúde, e-commerce, software/produto, banco, governo, indústria, educação). "
       "funcionarios = faixa aproximada (ex.: '1-50','51-200','201-1000','1000-5000','5000+','?'). "
       "Se não reconhecer a empresa, use porte 'Desconhecida' e funcionarios '?'. NÃO invente. "
       'Responda SOMENTE JSON: {"empresas":[{"empresa":"","porte":"","origem":"","setor":"","funcionarios":""}]}')


def pendentes(lista: list[str], porte_atual: dict, *, refaz: bool = False) -> list[str]:
    """Empresas que nem o headcount verificado nem uma estimativa anterior respondem — as únicas que valem uma
    chamada. Com `refaz`, as já estimadas voltam (as verificadas pelo headcount, nunca)."""
    faltando = []
    for nome in lista:
        ja = porte_atual.get(nome, {})
        if empresas.porte_por_headcount(ja.get("headcount_linkedin")):
            continue                      # dado verificado responde melhor que estimativa
        if ja.get("fonte") == "manual":
            continue                      # corrigido por uma pessoa: nem --refaz o devolve ao modelo
        if not refaz and not desconhecido(ja.get("porte")):
            continue                      # já estimada: reenviar só troca uma estimativa por outra
        faltando.append(nome)
    return faltando


def lista_de_empresas() -> list[str]:
    """Os nomes canônicos de hoje (`empresas_aliases`) mais a lista antiga, sem repetir, em ordem estável."""
    nomes = list(dados.ler("empresas_aliases")) if dados.caminho("empresas_aliases").exists() else []
    if dados.caminho("_empresas_lista").exists():
        nomes += [n for n in dados.ler("_empresas_lista") if n]
    return list(dict.fromkeys(nomes))


def aplica(registro: dict, item: dict, fonte: str, *, refaz: bool = False) -> bool:
    """Preenche o registro com a estimativa. Devolve se mudou algo.

    - Campo com valor conhecido só muda com `refaz`, e nunca para um "não sei".
    - Empresa que o modelo NÃO reconheceu (porte desconhecido) não ganha `origem`: o prompt força Nacional ou
      Internacional, e para quem ele não conhece isso é chute (em 2026-11-19, "Nacional" para todas)."""
    mudou = False
    reconheceu = not desconhecido(item.get("porte"))
    for campo in ("porte", "origem", "setor", "funcionarios"):
        novo = item.get(campo)
        if not novo or (campo == "origem" and not reconheceu):
            continue
        atual = registro.get(campo)
        if not desconhecido(atual) and (not refaz or desconhecido(novo)):
            continue                      # o que já se sabia fica
        if desconhecido(novo) and not desconhecido(atual):
            continue
        if atual != novo:
            registro[campo] = novo
            mudou = True
    if mudou:
        registro["fonte"] = fonte
    return mudou


def main(argv=None, *, chamar: llm_texto.Chamar | None = None, chamar_reserva: llm_texto.Chamar | None = None,
         espera: float = 1) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    refaz = "--refaz" in argv
    provedores = llm_texto.provedores(dados.ROOT, chamar=chamar, chamar_reserva=chamar_reserva)
    if not provedores:
        raise SystemExit(
            f"ABORT: {llm_texto.SEM_PROVEDOR} O caminho determinístico não precisa de chave: "
            "rode `python pipeline/classify_empresas.py`.")

    lista = lista_de_empresas()
    porte = dados.ler("empresas_porte") if dados.caminho("empresas_porte").exists() else {}

    alvos = pendentes(lista, porte, refaz=refaz)
    print(f"{len(lista)} empresas; {len(lista) - len(alvos)} já resolvidas (headcount verificado ou estimativa "
          f"anterior{'' if not refaz else '; --refaz: só o headcount conta'}); {len(alvos)} vão ao modelo")

    estimadas = 0
    for i in range(0, len(alvos), LOTE):
        bloco = alvos[i:i + LOTE]
        pedido = "Empresas:\n" + "\n".join(f"- {e}" for e in bloco)
        achado = llm_texto.responde_json(SYS, pedido, provedores, rotulo_do_lote=f"lote {i // LOTE + 1}")
        if achado is not None:
            resposta, prov = achado
            itens = resposta.get("empresas", []) if isinstance(resposta, dict) else []
            pedidas = set(bloco)
            for item in itens:
                nome = item.get("empresa") if isinstance(item, dict) else None
                if nome not in pedidas:
                    continue                  # vazio ou empresa que ninguém pediu: descartada
                # Aditivo: o que veio da company page permanece; desconhecido não apaga o conhecido.
                estimadas += aplica(porte.setdefault(nome, {"empresa": nome}), item, prov.rotulo, refaz=refaz)
            print(f"  lote {i // LOTE + 1}: {len(itens)} classificadas (acum {estimadas})", flush=True)
        time.sleep(espera)

    dados.gravar("empresas_porte", porte)
    print(f"TOTAL estimadas pelo modelo: {estimadas}/{len(alvos)} -> "
          f"{dados.caminho('empresas_porte')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
