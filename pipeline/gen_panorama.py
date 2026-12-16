"""Monta data/panorama.json — o que a página de panorama da coorte publica.

Substitui o antigo `gen_panorama.py`, que abria o `dashboard_alunos.html` e trocava, por
expressão regular, o conteúdo de `const DB = {alunos: [ ... ]}` e de `const SALTO=[...]` por
strings JavaScript montadas com f-string. Duas consequências disso.

A primeira: a anonimização — a parte mais delicada do repositório — era montagem de string. O
mesmo trecho decidia o que ocultar e como escrever a chave do objeto, e não havia como testar a
decisão separada da serialização. Agora ela vive em `egressos_core.panorama`, testada, e este
arquivo só projeta.

A segunda: os 64 KB de JavaScript resultantes eram a página. Quem visitava recebia um documento
com seis containers vazios e um script que os preenchia. Aqui os números viram dado, e a página
em Astro os transforma em HTML no build.

O cadastro real (`alunos.json`) NUNCA sai deste processo: entra aqui, sai anonimizado.
"""
from __future__ import annotations

import sys

from egressos_core import anonimizacao, dados, deflator, especializacao, experiencia, panorama
from egressos_core.deflator import Competencia
from egressos_core.paths import ROOT

#: Um perfil da coorte não tem série salarial comparável e fica fora do gráfico de salto. A
#: ausência é declarada no dado, e não numa frase escrita à mão embaixo do gráfico: quem
#: renderiza precisa poder dizer quantos ficaram fora sem que alguém atualize a prosa.
FORA_DO_SALTO = "gestão de produto — sem série comparável na fonte de mercado"


def _egresso(bruto: dict, rotulo: str, portes: dict, mes: str) -> panorama.Egresso:
    """Uma pessoa da coorte. `mes` (`AAAA-MM`) é a competência: quem não tem emprego atual sai com os campos de hoje
    nulos, sem passar pelas regras que dariam "Autônomo", "Nacional" e "Presencial" a quem simplesmente não tem
    vínculo, e com o tempo de carreira dos empregos passados (o período de estudo não conta)."""
    marcas = portes.keys()
    exps = tuple(
        panorama.Experiencia(
            cargo=panorama.limpa_cargo(e["cargo"], marcas=marcas),
            empregador=panorama.anonimiza_empregador(e.get("empresa"), portes=portes)[0],
            tipo=e.get("tipo") or "Full-time",
            inicio=e["inicio"],
            fim=e.get("fim"),
            area=e.get("area") or "dev",
        )
        for e in sorted(bruto["experiencias"], key=lambda e: e["inicio"])
    )
    base = dict(rotulo=rotulo, inicio_carreira=bruto["inicio_carreira_dev"], em_tech=bool(bruto["ainda_em_tech"]),
                experiencias=exps)
    if especializacao.sem_emprego(bruto):
        vigente = especializacao.situacao(bruto, mes) == "em_especializacao"
        return panorama.Egresso(
            **base, cargo_atual=None, empregador_atual=None, origem=None, modalidade=None, area_atual=None,
            sem_emprego_atual=True, em_especializacao=vigente and base["em_tech"],
            meses_empregado=experiencia.meses_empregado(bruto["experiencias"], ate=mes,
                                                        desde=bruto["inicio_carreira_dev"]))
    emp, origem = panorama.anonimiza_empregador(bruto.get("empresa_atual"), portes=portes)
    return panorama.Egresso(
        **base,
        cargo_atual=panorama.limpa_cargo(bruto["cargo_atual"], marcas=marcas),
        empregador_atual=emp,
        origem=origem,
        modalidade=panorama.modalidade_de(bruto.get("local_atual")),
        area_atual=bruto["area_atual"],
    )


def _publica(e: panorama.Experiencia, hoje: str) -> dict[str, object]:
    """Uma experiência como a página precisa dela: já com fim resolvido e duração calculada.

    O `fim` vazio significa "em curso", e quem desenha precisa de um número para a barra. A
    resolução acontece aqui, uma vez, em vez de em cada lugar que consome — era `const fim = e
    => e.fim || HOJE` chamado de quatro pontos diferentes do JavaScript.
    """
    fim = e.fim or hoje
    return {
        "cargo": e.cargo,
        "empregador": e.empregador,
        "tipo": e.tipo,
        "de": e.inicio,
        "ate": fim,
        "em_curso": e.fim is None,
        "de_extenso": panorama.por_extenso(e.inicio),
        "ate_extenso": None if e.fim is None else panorama.por_extenso(e.fim),
        "duracao": panorama.duracao(e.inicio, fim),
        "area": e.area,
        "area_nome": panorama.AREAS[e.area],
        "familia": e.familia,
    }


def monta(*, referencia: Competencia) -> dict[str, object]:
    # A ordem vem do dado e a guarda (cadastro x ordem, nos dois sentidos) para a etapa: silenciar encolheria ou
    # engordaria a coorte publicada sem aviso, e a página continuaria somando certo — só com gente de menos.
    cadastro = dados.cadastro()["alunos"]
    ordem = dados.ordem_de_anonimizacao({"alunos": cadastro})
    portes = dados.ler("empresas_porte")
    consolidado = dados.ler("consolidado")
    # A data de "hoje" vem do último mês publicado do IPCA, não do relógio: era `const HOJE =
    # "2026-07"` cravado no HTML, que envelhecia em silêncio e fazia toda barra em curso parar
    # no mês em que alguém editou o arquivo pela última vez. Agora ela chega de fora, resolvida
    # UMA vez pelo orquestrador e passada igual às 16 etapas.
    hoje = especializacao.mes_da_competencia(referencia)

    por_id = {a["id"]: a for a in cadastro}
    coorte = [_egresso(por_id[pid], anonimizacao.rotulo(i), portes, hoje) for i, pid in enumerate(ordem)]

    linhas = panorama.salto(consolidado["perfis"])
    ind = panorama.indicadores(coorte, hoje=hoje)

    return {
        "hoje": hoje,
        "hoje_extenso": panorama.por_extenso(hoje),
        "indicadores": ind,
        # A origem comum era a frase "IFES · LEDS / Prodest · Morpheus Jr." escrita no HTML.
        # Agora é contagem: quantos passaram por cada instituição de fomento.
        "origem_comum": _origem_comum(coorte),
        "eixo": panorama.eixo_de_anos(coorte, hoje=hoje),
        "familias": panorama.familias_usadas(coorte),
        "areas": panorama.areas_usadas(coorte),
        "coorte": [
            {
                "rotulo": p.rotulo,
                "cargo_atual": p.cargo_atual,
                "empregador_atual": p.empregador_atual,
                "origem": p.origem,
                "modalidade": p.modalidade,
                "area_atual": p.area_atual,
                "area_atual_nome": None if p.area_atual is None else panorama.AREAS[p.area_atual],
                "inicio_carreira": p.inicio_carreira,
                "anos_de_carreira": round(panorama.anos_de_carreira(p, hoje=hoje), 1),
                "em_tech": p.em_tech,
                "n_experiencias": len(p.experiencias),
                "experiencias": [_publica(e, hoje) for e in p.experiencias],
            }
            for p in coorte
        ],
        "salto": linhas,
        "salto_fora": {
            # Quem não tem emprego atual não tem série de mercado, mas não é "gestão de produto": o motivo fixo só vale
            # para quem sobra. O segundo motivo é `indicadores.sem_emprego_atual` (a lista de campos novos é fechada).
            "n": ind["n"] - len(linhas) - ind.get("sem_emprego_atual", 0),
            "motivo": FORA_DO_SALTO,
        },
        "aviso": (
            "ESTIMATIVA de mercado por trilha e experiência (Stack Overflow Developer Survey), "
            "não folha de pagamento. Pode estar acima ou abaixo do real."
        ),
        "privacidade": (
            "Coorte anonimizada: cada pessoa é um rótulo (A, B, C…). Empregador privado aparece "
            "como categoria — nacional, internacional ou setor público. Instituições públicas de "
            "fomento (IFES/LEDS, Prodest, FAPES, CAPES, CNPq) aparecem pelo nome porque têm "
            "centenas de bolsistas e não identificam ninguém. Cidade nunca aparece: só a "
            "modalidade de trabalho."
        ),
    }


def _origem_comum(coorte: list[panorama.Egresso]) -> list[dict[str, object]]:
    """Por quantas pessoas cada instituição de fomento passou, da maior para a menor."""
    contagem: dict[str, int] = {}
    for p in coorte:
        vistos = {e.empregador for e in p.experiencias
                  if e.empregador not in {"Empresa nacional", "Empresa internacional",
                                          "Setor público", "Autônomo"}}
        for v in vistos:
            contagem[v] = contagem.get(v, 0) + 1
    return [{"instituicao": k, "n": v}
            for k, v in sorted(contagem.items(), key=lambda kv: -kv[1])]


def executar(*, hoje: Competencia) -> dict:
    saida = monta(referencia=hoje)
    dados.gravar("panorama", saida)
    return saida


def main() -> int:
    saida = executar(hoje=deflator.data_referencia(dados.ler("ibge_series")))
    ind = saida["indicadores"]
    print(f"  coorte: {ind['n']} egressos (A–{saida['coorte'][-1]['rotulo']}) · "
          f"{ind['em_tech']} em tech · média {ind['anos_media']} anos "
          f"(mediana {ind['anos_mediana']})")
    print(f"  linha do tempo: {saida['eixo']['de']}–{saida['eixo']['ate']} · "
          f"{sum(p['n_experiencias'] for p in saida['coorte'])} experiências · "
          f"{len(saida['familias'])} famílias, {len(saida['areas'])} áreas")
    print(f"  salto: {len(saida['salto'])} perfis, {saida['salto_fora']['n']} fora")
    print("  origem comum: " + ", ".join(
        f"{o['instituicao'].split(' ·')[0]} {o['n']}" for o in saida["origem_comum"][:4]))
    print(f"OK: {dados.caminho('panorama').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
