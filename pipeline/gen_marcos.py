#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Produz o dataset dos marcos de carreira por grupo de formação (spec 012).

    alunos.json + perfis_linkedin.json + decisoes_bolsa.json  ->  este script  ->  data/marcos_de_carreira.json

A conta é de `egressos_core.marcos` (puro). Aqui ficam o que é de casca: ler os insumos, escolher o corte da carreira,
serializar o resultado (arredondamento, ordem, formas de supressão) e escrever o TEXTO das ressalvas com os números do
resultado — o texto é parte do dado, para que ressalva não se perca numa remarcação de página.

`hoje` (o mês-base do IBGE) é recebido e não usado: o corte da carreira é outra data, de propósito
(docs/ARQUITETURA.md, "As duas datas").

Uso:  python pipeline/gen_marcos.py     (só contagens no terminal: nenhum nome, slug ou id)
"""
from __future__ import annotations

import sys
from functools import partial

import analise as casca_analise  # `pipeline/analise.py`: o corte da carreira e as decisões de bolsa
from egressos_core import dados, deflator, especializacao, marcos
from egressos_core.analise import ROTULO_DA_VIA, porte_do_empregador
from egressos_core.deflator import Competencia
from egressos_core.estatistica import Intervalo, Mediana
from egressos_core.experiencia import PALAVRAS_DE_NIVEL
from egressos_core.marcos import Categoria, CurvaDoGrupo, PortaDoGrupo, ProporcaoNaFormatura, Suprimido

VERSAO = 1
ROTULO_PENDENTE = "Pendente de decisão"
SECAO = "primeiro_emprego"
ROTULOS_DAS_DIMENSOES = {"tipo": "Tipo de vínculo", "nivel_no_titulo": "Nível escrito no título",
                         "empregador": "Empregador"}
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro")


def corte_da_carreira() -> str:
    """O mês de corte (`"AAAA-MM"`) a partir da MESMA constante que mede os anos de carreira: uma origem só para
    "hoje da carreira"."""
    referencia = casca_analise.REFERENCIA_ANOS_CARREIRA
    ano = int(referencia)
    return f"{ano}-{round((referencia - ano) * 12) + 1:02d}"


def insumos(*, hoje: Competencia) -> dict:   # noqa: ARG001
    """Lê o que a conta precisa e nada mais do registro: o cadastro, os textos `formacao` por slug, as decisões e o
    porte do empregador (classificação de EMPRESAS, sem nenhum dado de pessoa)."""
    return {
        "alunos": dados.cadastro()["alunos"],
        "formacoes": marcos.formacao_por_slug(dados.ler("perfis_linkedin")["perfis"]),
        "decisoes": casca_analise._decisoes_bolsa(),
        "corte": corte_da_carreira(),
        "empregador_de": partial(porte_do_empregador, empresas_porte=dados.ler("empresas_porte")),
    }


# --------------------------------------------------------------------------- serialização

def _tres(x: float) -> float:
    return round(x, 3)


def _ic(i: Intervalo) -> list[float]:
    return [_tres(i.ic_inf), _tres(i.ic_sup)]


def _mediana_ic(m: Mediana) -> list[int | None]:
    return [m.ic_inf, m.ic_sup]


def _suprimido(grupo: str, s: Suprimido, chave_n: str = "n") -> dict:
    return {"grupo": grupo, "publicado": False, "motivo": s.motivo, chave_n: s.n}


def _curva(grupo: str, r: CurvaDoGrupo | Suprimido) -> dict:
    if isinstance(r, Suprimido):
        return _suprimido(grupo, r)
    return {"grupo": grupo, "publicado": True, "n": r.n, "eventos": r.eventos, "censurados": r.censurados,
            "tempo_zero": r.tempo_zero, "mediana_meses": r.mediana.meses, "mediana_ic95": _mediana_ic(r.mediana),
            "curva": [{"mes": p.mes, "proporcao": _tres(p.proporcao), "ic_inf": _tres(p.ic_inf),
                       "ic_sup": _tres(p.ic_sup), "em_risco": p.em_risco} for p in r.curva]}


def _formatura(grupo: str, r: ProporcaoNaFormatura | Suprimido) -> dict:
    if isinstance(r, Suprimido):
        return _suprimido(grupo, r, "formados")
    return {"grupo": grupo, "publicado": True, "formados": r.formados, "ainda_cursando": r.ainda_cursando,
            "empregados": r.empregados, "proporcao": _tres(r.intervalo.proporcao), "ic95": _ic(r.intervalo)}


def _cobertura(grupo: str, c: marcos.Cobertura) -> dict:
    return {"grupo": grupo, "n_grupo": c.n_grupo, "com_origem": c.com_origem,
            "origem_so_com_ano": c.origem_so_com_ano,
            "fora": [{"motivo": m, "n": n} for m, n in c.fora.items()]}


# --------------------------------------------------------------------------- o texto das ressalvas

def _porta_do_grupo(grupo: str, r: PortaDoGrupo | Suprimido) -> dict:
    if isinstance(r, Suprimido):
        return _suprimido(grupo, r, "n_grupo")
    return {"grupo": grupo, "publicado": True, "n_grupo": r.n_grupo, "com_primeiro_emprego": r.com_primeiro_emprego,
            "sem_primeiro_emprego": r.sem_primeiro_emprego,
            "dimensoes": {d: _dimensao(r.dimensoes[d]) for d in marcos.DIMENSOES_DA_PORTA}}


def _dimensao(r: tuple[Categoria, ...] | Suprimido) -> dict:
    if isinstance(r, Suprimido):
        return {"publicado": False, "motivo": r.motivo}
    return {"publicado": True,
            "categorias": [{"categoria": c.categoria, "n": c.n, "proporcao": _tres(c.intervalo.proporcao),
                            "ic95": _ic(c.intervalo)} for c in r]}


def _efeitos(mapa: dict[str, float]) -> list[dict]:
    return [{"entre": chave.split("×"), "pp": round(pp)} for chave, pp in mapa.items()]


def _secao_do_marco(r: marcos.ResultadoDoMarco) -> dict:
    return {"desde": "inicio_da_formacao", "ressalvas": list(r.ressalvas),
            "cobertura": [_cobertura(g, r.cobertura[g]) for g in marcos.GRUPOS_COMPARADOS],
            "por_grupo": [_curva(g, r.por_grupo[g]) for g in marcos.GRUPOS_COMPARADOS]}


def _ressalvas(ids: list[str], resultado: marcos.ResultadoDoMarco, corte: str, efeitos: list[dict],
               efeitos_da_porta: list[dict] | None = None, *, todos_em_tech: bool = True) -> list[dict]:
    """O texto de cada ressalva obrigatória, com os números do resultado (`dataset-marcos-de-carreira.md`)."""
    ano, mes = corte.split("-")
    mes_por_extenso = MESES[int(mes) - 1]
    cob = resultado.cobertura
    origem = "; ".join(f'{ROTULO_DA_VIA[g]}: {cob[g].com_origem} de {cob[g].n_grupo}' for g in marcos.GRUPOS_COMPARADOS)
    if efeitos:
        e = efeitos[0]
        efeito = (f'Com grupos deste tamanho, diferenças menores que {e["pp"]} pontos percentuais entre '
                  f'{ROTULO_DA_VIA[e["entre"][0]]} e {ROTULO_DA_VIA[e["entre"][1]]} podem ser acaso')
        if efeitos_da_porta:
            efeito += f' (na porta de entrada, o grupo inteiro conta: {efeitos_da_porta[0]["pp"]} pontos)'
        efeito += ". "
    else:
        efeito = "Algum grupo é pequeno demais para ser comparado: não há diferença que se possa afirmar. "
    texto = {
        "associacao_nao_causa": (
            "Associação, não causa", "Mostra associação, não causa: quem fez bolsa pode ser diferente de quem não fez "
            "em muita coisa que não medimos."),
        "so_localizados_no_linkedin": (
            "Só quem foi achado no LinkedIn",
            "Só entram egressos localizados no LinkedIn. O que a pessoa não pôs no perfil não existe aqui."),
        "origem_no_texto_do_perfil": (
            "Início do curso lido do perfil",
            "O início e o fim do curso vêm do texto de formação do próprio perfil, e só entra quem tem o curso do "
            f"Ifes datado nele. Pessoas com o curso datado, por grupo: {origem}. Quase todas são de turmas recentes. "
            "Quando o perfil só traz o ano, o início conta como janeiro e o fim como julho."),
        "tamanho_e_efeito_minimo": (
            "Grupos pequenos",
            efeito + "Nada aqui é \"significativo\": são descrições do que o grupo mostra, não testes."),
        "nivel_so_pelo_titulo": (
            "Nível lido só do título",
            "O nível vem só das palavras do título do cargo (sênior, pleno, júnior, especialista, \"lead\", "
            "coordenação e parecidas), como palavra inteira; os anos de carreira não entram. \"Gerente\", \"líder\" "
            "e \"manager\" não estão na lista, então parte da liderança de gestão não aparece. O marco de primeiro "
            "cargo sênior ou de liderança só enxerga as palavras de sênior e de especialista dessa lista."),
        "permanencia_nao_medida": (
            "Permanência em tecnologia não é medida",
            ("O cadastro só tem quem está em tecnologia; permanência não é medida. Quem saiu da área não aparece, "
             "então não dá para dizer quanto tempo cada grupo ficou nela.") if todos_em_tech else
            ("Permanência não é medida: o cadastro guarda só a decisão de hoje sobre seguir em tecnologia, então "
             "não dá para dizer quanto tempo cada grupo ficou nela.")),
        "renda_nao_compara": (
            "Por que não comparamos renda",
            "A renda estimada não compara grupos: ela é calculada pelos anos de experiência, então mediria o "
            "modelo, não a carreira."),
        "quem_conta_como_bolsista": (
            "Quem conta como bolsista",
            "Bolsista é quem teve, na formação, ao menos um vínculo pago por bolsa de pesquisa, extensão ou "
            "monitoria. Casos duvidosos foram decididos um a um, e se parte deles foi bolsa registrada como "
            "estágio, os bolsistas estão subcontados."),
        "direto_e_estrutural": (
            "Direto ao mercado",
            "O grupo direto não tem vínculo de formação por definição: o primeiro vínculo dele é o primeiro "
            "emprego."),
        "retrato_da_coleta": (
            "Retrato da coleta",
            f"O perfil conta como estava na coleta; a data de corte é {mes_por_extenso} de {ano}. Quem ainda não tinha o primeiro "
            "emprego nessa data aparece como \"ainda não chegou\", não como \"nunca chegará\"."),
    }
    return [{"codigo": i, "titulo": texto[i][0], "texto": texto[i][1]} for i in ids]


def montar(**insumos_: object) -> dict:
    """O dataset publicado, a partir dos insumos (`alunos`, `formacoes`, `decisoes`, `corte`)."""
    m = marcos.montar(insumos_["alunos"], insumos_["formacoes"], insumos_["decisoes"],  # type: ignore[arg-type]
                      corte=insumos_["corte"],                                          # type: ignore[arg-type]
                      empregador_de=insumos_["empregador_de"])                         # type: ignore[arg-type]
    pe = m.primeiro_emprego
    efeitos = _efeitos(pe.efeito_minimo_detectavel_pp)
    porta = m.porta_de_entrada
    assert porta is not None, "a casca injeta `empregador_de`: sem ele não há porta de entrada"
    efeitos_da_porta = _efeitos(porta.efeito_minimo_detectavel_pp)
    sl = m.senior_ou_lideranca
    assert sl is not None
    ids = list(dict.fromkeys([*pe.ressalvas, *porta.ressalvas, *sl.ressalvas]))
    return {
        "versao": VERSAO,
        "corte": m.corte,
        "limites": {"n_minimo_grupo": marcos.N_MINIMO_GRUPO, "celula_minima": marcos.CELULA_MINIMA,
                    "em_risco_minimo": marcos.EM_RISCO_MINIMO, "confianca": 0.95,
                    "metodo_curva": "Kaplan–Meier; IC 95% log-log (Greenwood); mediana por inversão da banda",
                    "metodo_proporcao": "Wilson 95%"},
        "grupos": [*({"grupo": g, "rotulo": ROTULO_DA_VIA[g], "n": m.grupos[g]} for g in marcos.GRUPOS_COMPARADOS),
                   {"grupo": "pendente", "rotulo": ROTULO_PENDENTE, "n": m.grupos["pendente"], "comparado": False}],
        "ressalvas": _ressalvas(ids, pe, m.corte, efeitos, efeitos_da_porta,
                                todos_em_tech=especializacao.todos_em_tecnologia(insumos_["alunos"])),  # type: ignore[arg-type]
        SECAO: {
            "desde": "inicio_da_formacao",
            "ressalvas": list(pe.ressalvas),
            "cobertura": [_cobertura(g, pe.cobertura[g]) for g in marcos.GRUPOS_COMPARADOS],
            "por_grupo": [_curva(g, pe.por_grupo[g]) for g in marcos.GRUPOS_COMPARADOS],
            "na_formatura": [_formatura(g, pe.na_formatura[g]) for g in marcos.GRUPOS_COMPARADOS],
            "efeito_minimo_detectavel_pp": efeitos,
        },
        "porta_de_entrada": {
            "ressalvas": list(porta.ressalvas),
            "dimensoes": [{"dimensao": d, "rotulo": ROTULOS_DAS_DIMENSOES[d]} for d in marcos.DIMENSOES_DA_PORTA],
            "por_grupo": [_porta_do_grupo(g, porta.por_grupo[g]) for g in marcos.GRUPOS_COMPARADOS],
            "efeito_minimo_detectavel_pp": efeitos_da_porta,
        },
        "senior_ou_lideranca": {
            "desde": "inicio_da_formacao",
            "termos": [*PALAVRAS_DE_NIVEL["senior"], *PALAVRAS_DE_NIVEL["espec"]],
            **{k: v for k, v in _secao_do_marco(sl).items() if k != "desde"},
            "efeito_minimo_detectavel_pp": _efeitos(sl.efeito_minimo_detectavel_pp),
        },
    }


def executar(*, hoje: Competencia) -> dict:
    """`hoje` não é usado: o corte da carreira é outra data (docstring do módulo)."""
    artefato = montar(**insumos(hoje=hoje))
    dados.gravar("marcos_de_carreira", artefato)
    return artefato


def main() -> int:
    a = executar(hoje=deflator.data_referencia(dados.ler("ibge_series")))
    print(f"OK — {dados.caminho('marcos_de_carreira')} · corte {a['corte']}")
    print("  grupos: " + " · ".join(f"{g['grupo']} {g['n']}" for g in a["grupos"]))
    pe = a[SECAO]
    for c in pe["cobertura"]:
        fora = ", ".join(f"{f['motivo']} {f['n']}" for f in c["fora"]) or "nenhum"
        print(f"  {c['grupo']}: com origem {c['com_origem']} de {c['n_grupo']} "
              f"(só com ano {c['origem_so_com_ano']}) · fora: {fora}")
    for g in pe["por_grupo"]:
        if g["publicado"]:
            print(f"  {g['grupo']}: curva n={g['n']} eventos={g['eventos']} censurados={g['censurados']} "
                  f"tempo_zero={g['tempo_zero']} mediana={g['mediana_meses']} ic95={g['mediana_ic95']}")
        else:
            print(f"  {g['grupo']}: suprimido ({g['motivo']}, n={g['n']})")
    for g in pe["na_formatura"]:
        if g["publicado"]:
            print(f"  {g['grupo']}: na formatura {g['empregados']} de {g['formados']} "
                  f"(prop {g['proporcao']}, ic95 {g['ic95']}; cursando {g['ainda_cursando']})")
        else:
            print(f"  {g['grupo']}: na formatura suprimido ({g['motivo']}, formados={g['formados']})")
    print(f"  efeito mínimo (pp): {pe['efeito_minimo_detectavel_pp']}")
    pa = a["porta_de_entrada"]
    for g in pa["por_grupo"]:
        if not g["publicado"]:
            print(f"  {g['grupo']}: porta suprimida ({g['motivo']}, n={g['n_grupo']})")
            continue
        print(f"  {g['grupo']}: porta n={g['n_grupo']} com primeiro emprego={g['com_primeiro_emprego']}")
        for nome, d in g["dimensoes"].items():
            cats = ", ".join(f"{c['categoria']} {c['n']}" for c in d["categorias"]) if d["publicado"] \
                else f"suprimida ({d['motivo']})"
            print(f"    {nome}: {cats}")
    print(f"  efeito mínimo da porta (pp): {pa['efeito_minimo_detectavel_pp']}")
    sl = a["senior_ou_lideranca"]
    for g in sl["por_grupo"]:
        if g["publicado"]:
            print(f"  {g['grupo']}: sênior/liderança n={g['n']} eventos={g['eventos']} censurados={g['censurados']} "
                  f"tempo_zero={g['tempo_zero']} mediana={g['mediana_meses'] if g['mediana_meses'] is not None else 'não alcançada'} "
                  f"ic95={g['mediana_ic95']}")
        else:
            print(f"  {g['grupo']}: sênior/liderança suprimido ({g['motivo']}, n={g['n']})")
    print(f"  efeito mínimo de sênior/liderança (pp): {sl['efeito_minimo_detectavel_pp']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
