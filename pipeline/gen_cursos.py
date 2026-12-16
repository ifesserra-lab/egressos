#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gera o recorte por curso — BSI e ECA lado a lado, cada um com os seus.

O que sai, por curso: as contagens da cobertura (fila do SIGA, processados, confirmados e por
qual caminho), a distribuição CRUA de cargos e empresas, e a VITRINE dos confirmados da
coleta — nome, cargo, empresa, cidade e o endereço do perfil, o mesmo nível LinkedIn do
egressos_perfil. A vitrine saiu daqui e voltou no mesmo dia, e as duas decisões são do Paulo
em 2026-08-16: saiu às contagens ("não precisam saber"), voltou quando a página da ECA
precisou mostrar quem são — a ECA não tem ninguém no estudo original, e sem esta vitrine o
recorte dela seria só número. Duas fontes alimentam o recorte, e quem está nas duas conta UMA vez:

  egressos_perfil    o estudo — todo do BSI, com cargo e empresa curados. Entra na CONTA; nenhum registro individual sai daqui.
  perfis_linkedin    a coleta dos formandos do SIGA — só o topo do perfil, cru. Daqui contam
                     só os CONFIRMADOS (formação IFES lida, ou decisão humana registrada
                     em perfis_conferidos.json).

ZERO campo de renda — a faixa mora em `renda_por_senioridade`, sem chave de pessoa, e a
página que quiser mostrá-la lê de lá. Empresa aqui é dado público de EMPRESA (quem contrata),
nunca ligado a uma pessoa: a ligação nome↔empresa mora só na busca.

CARGO E EMPRESA SAEM CRUS DE PROPÓSITO. O vocabulário de área do estudo não cobre a ECA, e
não vai cobrir por dedução minha: os termos têm de nascer do que essas pessoas escrevem sobre
si (`busca_perfis.py` explica a decisão). Contar strings idênticas é o máximo de agregação
que não inventa vocabulário.

Uso:  python pipeline/gen_cursos.py
"""
from __future__ import annotations

import collections
import sys

from egressos_core import casamento, dados, jornada, vitrine
from egressos_core.fila_coleta import perfil_url
from egressos_core.text import strip_accents

CURSOS = {
    "bsi": "Sistemas de Informação",
    "eca": "Engenharia de Controle e Automação",
}

#: Quantas linhas as distribuições de cargo e empresa mostram. Corte de exibição sobre a
#: contagem agregada — abaixo dele só muda a ordem, nunca o dado de alguém.
TOP = 12


def _limpo(texto):
    """Campo cru utilizável: espaço normalizado; vazio e '-' viram None."""
    if not texto:
        return None
    plano = " ".join(str(texto).split())
    return plano if plano and plano != "-" else None


def _linhas_do_estudo(perfil):
    """Cargo e empresa de quem está no estudo original — SÓ os campos contáveis.
    O nome entra na conta e morre aqui dentro: serve para casar o curso, nunca para sair."""
    return [{
        "nome": e["nome"],
        "perfil": casamento.slug_de_perfil(e.get("linkedin")),
        "cargo": _limpo(e.get("cargo_atual")),
        "empresa": _limpo(e.get("empresa_atual")),
        # Quem não tem emprego atual (spec 015) conta à parte: sem cargo, mas não "cargo não lido".
        "sem_emprego": e.get("posicao_atual") is not None,
        "fonte": "estudo",
    } for e in perfil["egressos"]]


def _linhas_da_coleta(coleta):
    """Cargo e empresa dos confirmados da coleta. Quem entrou só pela mão pode não ter
    cargo — a conferência humana confirma a PESSOA; o topo do perfil só existe se a busca
    o leu.

    Sem topo lido, o cargo vem da POSIÇÃO EM CURSO da trajetória, quando ela existe. Em
    16/10/2026 a ECA dizia "16 dos 45 têm cargo lido" enquanto 26 dos outros 29 tinham o
    emprego atual gravado na segunda passada — a página declarava ausente um dado que o
    repositório tinha. `cargo_de` diz de qual das duas leituras o texto saiu."""
    linhas = []
    for p in coleta["perfis"]:
        if not p.get("confirmado"):
            continue
        cargo, empresa = _limpo(p.get("cargo_atual")), _limpo(p.get("empresa_atual"))
        cargo_de = "topo" if cargo else None
        if not cargo:
            atual = _posicao_em_curso(p.get("experiencias"))
            if atual:
                cargo, empresa, cargo_de = atual["cargo"], atual["empresa"], "trajetoria"
        slug = p.get("slug")
        linhas.append({"nome": p["nome"], "cargo": cargo, "empresa": empresa,
                       "perfil": casamento.slug_de_perfil(perfil_url(slug)) if slug else None,
                       "cargo_de": cargo_de, "fonte": "coleta"})
    return linhas


def _so_na_coleta(do_estudo, da_coleta):
    """As linhas da coleta de quem NÃO está no estudo, dentro de um curso.

    Somar as duas listas contava duas vezes quem está nas duas: em dez/2026 o BSI anunciava 305
    egressos, e 49 eram repetidos. É a mesma pessoa quem tem o mesmo perfil ou o mesmo nome
    completo no mesmo curso (há quem tenha dois perfis). Vale a linha do estudo, que é curada."""
    def nome(v):
        return " ".join(strip_accents(v["nome"]).lower().split())

    perfis = {v["perfil"] for v in do_estudo} - {None}
    nomes = {nome(v) for v in do_estudo}
    return [v for v in da_coleta if v["perfil"] not in perfis and nome(v) not in nomes]


def _posicao_em_curso(experiencias):
    """A primeira posição sem fim da jornada publicável — o LinkedIn lista da mais recente.

    Passa pelo mesmo filtro da vitrine: se a jornada é recusada (campos deslocados, byte
    nulo), o cargo atual também é, senão a barra afirmaria o que o cartão esconde."""
    campos = ("cargo", "empresa", "tipo", "inicio", "fim", "local")
    for pos in _jornada_publicavel(experiencias, campos):
        if "fim" not in pos and pos.get("inicio") and _limpo(pos.get("cargo")):
            return {"cargo": _limpo(pos["cargo"]), "empresa": _limpo(pos.get("empresa")),
                    "local": _limpo(pos.get("local"))}
    return None


def _atual_do_cartao(p):
    """Cargo, empresa e local que o cartão mostra — do topo do perfil, ou da posição em curso.

    A mesma regra de `_linhas_da_coleta`, aplicada ao cartão: sem ela, a barra contava a
    Vale de quem tem a Vale só na trajetória, e o cartão da mesma pessoa dizia "empresa
    ainda não lida". Em 19/10/2026, 29 dos 83 cartões da ECA estavam assim.

    Cargo e empresa trocam JUNTOS: os dois do topo ou os dois da posição em curso, para não
    casar o cargo de uma leitura com a empresa de outra. O local tem fallback próprio — o do
    topo é onde a pessoa mora, o da posição é onde o emprego fica, e na falta do primeiro o
    segundo ainda situa a pessoa melhor que nada."""
    cargo, empresa = _limpo(p.get("cargo_atual")), _limpo(p.get("empresa_atual"))
    local = _limpo(p.get("local"))
    atual = None if (cargo or empresa) and local else _posicao_em_curso(p.get("experiencias"))
    if atual and not (cargo or empresa):
        cargo, empresa = atual["cargo"], atual["empresa"]
    if atual and not local:
        local = atual["local"]
    return cargo, empresa, local


def _linkedin(slug):
    """`in/fulano` → endereço completo do perfil. Aceita com/sem barra, com/sem domínio.

    Mesma regra de `fila_coleta.perfil_url`: slug puro vira `in/<slug>` (o link da vitrine tem
    de abrir). Sem slug, sem endereço.
    """
    limpo = (slug or "").strip().strip("/")
    limpo = limpo.split("linkedin.com/")[-1].split("?")[0].strip("/")
    return perfil_url(limpo) if limpo else None


def _vitrine_da_coleta(coleta, curso):
    """A vitrine nomeada dos confirmados da coleta, de UM curso.

    Os campos são os do contrato do egressos_perfil — nome, cargo, empresa, cidade, endereço
    do perfil — mais o monograma, que vem de `egressos_core.vitrine` pela mesma razão de
    sempre: a regra tem decisão dentro e mora num lugar só. `headline` NÃO sai (texto livre).

    A jornada sai da segunda passada (`busca_perfis.py --trajetoria`) e sai PROJETADA na
    lista fechada de campos — cargo, empresa, tipo, início, fim, duração, local. Não é o
    bruto: o prompt da passada nem captura a `descricao`, e a projeção aqui garante que um
    campo novo no cru não vaza para o publicável por acidente.

    A projeção passa por `egressos_core.jornada.normaliza`, e é aí que a forma das duas
    fontes converge: a passada grava o texto CRU da página (`"Apr 2021"`, `"Present"`,
    `"5 yrs 5 mos"`) e o cadastro do estudo já guarda normalizado (`"2023-10"`, `fim: null`,
    `"2 anos 10 meses"`). Sem essa passagem, o cartão publicava inglês numa página em
    português — e publicava também o resto de seletor que a raspagem deixa (`"-> -"` em 20
    das 150 posições da primeira coleta). O que o normalizador NÃO faz é vocabulário: `tipo`
    passa como veio, `Integral` e `Full-time` seguem distintos."""
    JORNADA_PUBLICA = ("cargo", "empresa", "tipo", "inicio", "fim", "duracao", "local")
    cartoes = []
    for p in coleta["perfis"]:
        if not (p.get("confirmado") and p.get("curso") == curso and p.get("slug")):
            continue
        cargo, empresa, local = _atual_do_cartao(p)
        cartoes.append({
            "nome": p["nome"],
            "monograma": vitrine.monograma(p["nome"]),
            "cargo": cargo,
            "empresa": empresa,
            "local": local,
            "linkedin": _linkedin(p.get("slug")),
            "jornada": _jornada_publicavel(p.get("experiencias"), JORNADA_PUBLICA),
        })
    return sorted(cartoes, key=lambda v: v["nome"])


def _cargos_no_tempo(cartoes):
    """Os cargos das jornadas: quantos já ocuparam cada um, quantos começaram nele, quantos
    estão nele hoje — e a sequência de cada pessoa, do primeiro cargo ao atual.

    Sai só do que a vitrine JÁ publica (a jornada projetada de cada cartão), então não expõe
    campo novo. O texto é o que a pessoa escreveu; a única junção é por caixa e espaço
    ("Analista de automação" = "Analista de Automação"), que não é vocabulário — classificar
    "Automation Analyst" junto de "Analista de automação" seria, e fica para quando o dado
    der a lista. A grafia exibida é a mais frequente entre as que se juntaram.

    O LinkedIn lista da posição mais recente para a mais antiga: a última da jornada é o
    primeiro cargo; o atual é a primeira SEM fim. Quem não tem posição em curso tem passado,
    mas não tem "hoje" — não conta na coluna."""
    def chave(texto):
        return " ".join((texto or "").split()).casefold()

    grafias = collections.defaultdict(collections.Counter)
    ocuparam = collections.defaultdict(set)
    primeiro, atual = collections.Counter(), collections.Counter()
    trajetorias = []
    for c in cartoes:
        posicoes = [j for j in c.get("jornada") or [] if _limpo(j.get("cargo"))]
        if not posicoes:
            continue
        for j in posicoes:
            grafias[chave(j["cargo"])][_limpo(j["cargo"])] += 1
            ocuparam[chave(j["cargo"])].add(c["nome"])
        primeiro[chave(posicoes[-1]["cargo"])] += 1
        em_curso = next((j for j in posicoes if not j.get("fim")), None)
        if em_curso:
            atual[chave(em_curso["cargo"])] += 1
        trajetorias.append({
            "nome": c["nome"],
            "passos": [{"ano": (j.get("inicio") or "")[:4] or None, "cargo": _limpo(j["cargo"]),
                        "em_curso": not j.get("fim")}
                       for j in reversed(posicoes)],
        })
    cargos = sorted(({
        "texto": grafias[k].most_common(1)[0][0],
        "ocuparam": len(ocuparam[k]),
        "primeiro": primeiro[k],
        "atual": atual[k],
    } for k in ocuparam), key=lambda x: (-x["ocuparam"], -x["atual"], x["texto"]))
    return {
        "pessoas": len(trajetorias),
        "cargos_distintos": len(cargos),
        "cargos": cargos,
        "trajetorias": sorted(trajetorias, key=lambda t: t["nome"]),
    }


def _empresas_na_jornada(cartoes):
    """TODAS as empresas por onde os egressos passaram — da jornada inteira, não só do cargo
    atual — com quantas pessoas passaram por cada uma e quantas estão nela hoje.

    A distribuição de `empresas` corta nos 12 primeiros e olha só o emprego atual; a pergunta
    "quem contrata quem sai do curso" é sobre o currículo inteiro (pedido do Paulo em
    2026-10-19). Conta PESSOA, não posição: três cargos na Vale são uma pessoa na Vale.

    Mesma junção de `_cargos_no_tempo` — caixa e espaço, nada mais. "ArcelorMittal" e
    "ArcelorMittal Brasil" seguem separadas: agrupar razão social é vocabulário, e mora em
    `empresas_aliases` quando alguém o curar para a ECA."""
    def chave(texto):
        return " ".join((texto or "").split()).casefold()

    grafias = collections.defaultdict(collections.Counter)
    passaram = collections.defaultdict(set)
    hoje = collections.defaultdict(set)
    for c in cartoes:
        for j in c.get("jornada") or []:
            empresa = _limpo(j.get("empresa"))
            if not empresa:
                continue
            grafias[chave(empresa)][empresa] += 1
            passaram[chave(empresa)].add(c["nome"])
            if not j.get("fim"):
                hoje[chave(empresa)].add(c["nome"])
    return sorted(({
        "texto": grafias[k].most_common(1)[0][0],
        "pessoas": len(passaram[k]),
        "hoje": len(hoje[k]),
    } for k in passaram), key=lambda x: (-x["pessoas"], -x["hoje"], x["texto"]))


def _jornada_publicavel(experiencias, campos):
    """A jornada projetada e normalizada — ou VAZIA, se alguma posição veio mal lida.

    Recusa por PESSOA, não por posição. Uma jornada é uma sequência: publicar o subconjunto
    que sobrou afirma, sem dizer, que é a carreira inteira. O perfil quebrado da coleta de
    03/09/2026 tinha 6 posições, 5 com os campos deslocados — mostrar a 6ª faria o cartão
    dele exibir um emprego onde houve seis, o que é pior que não exibir nada.

    Sem jornada, o cartão diz "trajetória ainda não coletada" — que é verdade: nada
    utilizável foi capturado. `busca_perfis.py` relê o perfil e ela volta inteira.
    """
    posicoes = [{c: x.get(c) for c in campos} for x in (experiencias or [])]
    if any(not jornada.plausivel(pos) for pos in posicoes):
        return []
    return [jornada.normaliza(pos) for pos in posicoes]


def _distribuicao(linhas, campo, top=TOP):
    """Contagem do texto cru, string idêntica a string idêntica. Sem classificar.
    `top=None` devolve a distribuição inteira — a página lista todos os cargos atuais."""
    freq = collections.Counter(v[campo] for v in linhas if _tem_letra(v[campo]))
    return [{"texto": texto, "n": n} for texto, n in freq.most_common(top)]


def _tem_letra(texto):
    """Cargo "--" é resto de raspagem, não cargo: sem uma letra, não entra na contagem."""
    return bool(texto) and any(ch.isalpha() for ch in texto)


def _cobertura(linhas, campo):
    """Quantas das `linhas` têm o campo — o DENOMINADOR da distribuição ao lado.

    Existe por causa de uma leitura errada que a página convidava. A ECA anuncia "28 egressos
    identificados" e desenhava as barras de cargo logo abaixo; as barras somam 11, porque 17
    dos 28 foram confirmados por conferência humana e a página do perfil nunca foi lida — sem
    cargo, não entram em distribuição nenhuma. Nada dizia isso, então o gráfico parecia estar
    perdendo gente.

    `_distribuicao` sozinha não consegue contar isto: ela já filtrou os vazios, e `sum(n)` dá
    11 sem saber que o universo era 28. O par (contagem, base) tem de sair daqui.
    """
    return {"com": sum(1 for v in linhas if v[campo]), "de": len(linhas)}


def recorte():
    perfil = dados.ler("egressos_perfil")
    coleta = dados.ler("perfis_linkedin")
    fila = dados.ler("formandos_a_buscar")

    fila_por_curso = collections.Counter(p["curso"] for p in fila["fila"])
    processados = collections.Counter(p["curso"] for p in coleta["perfis"])
    # Quem não foi confirmado nem falhou a rodada se divide em DOIS, e a página os somava sob
    # o rótulo "aguardando conferência". Em 16/10/2026 eram 15 na ECA, dos quais só 2 de fato
    # aguardavam: os outros 13 eram busca concluída sem achar ninguém.
    #
    #   aguardando conferência  `achado` — a busca VIU um perfil (nome e ES batendo) sem IFES
    #                           na formação lida; falta gente decidir se é a pessoa.
    #   não identificado        sem `achado` — só homônimos, ou nada. É RESULTADO, não fila:
    #                           o que falta é conhecimento que o LinkedIn não tem.
    sem_identidade = [p for p in coleta["perfis"]
                      if not p.get("confirmado") and not p.get("falhou_a_rodada")]
    aguardando = collections.Counter(p["curso"] for p in sem_identidade if p.get("achado"))
    nao_ident = collections.Counter(p["curso"] for p in sem_identidade if not p.get("achado"))
    a_mao = collections.Counter(
        p["curso"] for p in coleta["perfis"]
        if p.get("confirmado") and p.get("confirmado_por") == "conferência humana")
    # A rodada que o LinkedIn não carregou E que segue sem identidade. Sem esta contagem a
    # aritmética da página NÃO FECHA: o BSI dizia 66 processados, e 64 confirmados + 1
    # aguardando conferência somam 65. O 66º existia — falhou e ninguém o publicava.
    # `busca_perfis.py --refazer` é quem o retoma.
    #
    # O `not confirmado` não é detalhe: `falhou_a_rodada` PERMANECE gravado em quem falhou
    # numa rodada e foi achado na seguinte. Contar o flag cru dava 3 no BSI e a soma passava
    # de 66 para 68 — a contagem criada para fechar a conta quebrava a conta. A partição
    # correta é confirmado | falhou-e-não-confirmado | aguardando conferência | não
    # identificado, e ela soma exatamente os processados nos dois cursos.
    falhou = collections.Counter(
        p["curso"] for p in coleta["perfis"]
        if p.get("falhou_a_rodada") and not p.get("confirmado"))

    cursos = {}
    for curso, nome_curso in CURSOS.items():
        do_estudo = [v for v in _linhas_do_estudo(perfil) if _curso_do_estudo(perfil, v["nome"]) == curso]
        da_coleta = [v for v in _linhas_da_coleta(coleta) if _curso_da_coleta(coleta, v["nome"]) == curso]
        so_na_coleta = _so_na_coleta(do_estudo, da_coleta)
        linhas = do_estudo + so_na_coleta
        vitrine_do_curso = _vitrine_da_coleta(coleta, curso)
        n_sem_emprego = sum(1 for v in do_estudo if v.get("sem_emprego"))
        cursos[curso] = {
            "curso": curso,
            "nome_curso": nome_curso,
            "contagens": {
                "formandos_na_fila": fila_por_curso.get(curso, 0),
                "processados_pela_coleta": processados.get(curso, 0),
                "confirmados_pela_coleta": len(da_coleta),
                "confirmados_a_mao": a_mao.get(curso, 0),
                "aguardando_conferencia": aguardando.get(curso, 0),
                "nao_identificados": nao_ident.get(curso, 0),
                "falhou_a_rodada": falhou.get(curso, 0),
                "no_estudo_original": len(do_estudo),
                "so_na_coleta": len(so_na_coleta),
                "identificados": len(linhas),
                # Só quando houver alguém (D10). Só o estudo tem `posicao_atual`: a coleta não é tocada.
                **({"sem_emprego_atual": n_sem_emprego} if n_sem_emprego else {}),
            },
            "cargos": _distribuicao(linhas, "cargo"),
            "cargos_todos": _distribuicao(linhas, "cargo", top=None),
            "empresas": _distribuicao(linhas, "empresa"),
            # A cobertura de cargo/empresa é sobre `linhas` (o universo das CONTAGENS: estudo
            # + quem só está na coleta). A de jornada é sobre a VITRINE, que é outro universo — só a coleta,
            # e só quem tem slug. Medir as três no mesmo denominador diria que faltam
            # jornadas dos 50 do estudo, que nem passam pela vitrine.
            "cobertura": {
                "cargo": _cobertura(linhas, "cargo"),
                # Dos que têm cargo, quantos vieram da posição em curso da trajetória e não
                # do topo do perfil — a página diz as duas parcelas.
                "cargo_da_trajetoria": sum(1 for v in linhas
                                           if v.get("cargo_de") == "trajetoria"),
                "empresa": _cobertura(linhas, "empresa"),
                "jornada": _cobertura(vitrine_do_curso, "jornada"),
            },
            "vitrine": vitrine_do_curso,
            "cargos_no_tempo": _cargos_no_tempo(vitrine_do_curso),
            "empresas_na_jornada": _empresas_na_jornada(vitrine_do_curso),
        }
    return {
        "titulo": "Recorte por curso — BSI e ECA, contagens e distribuições cruas",
        "gerado_por": "pipeline/gen_cursos.py",
        "atencao": ("Vitrine nomeada no contrato do egressos_perfil (nome, cargo, empresa, "
                    "cidade, endereço do perfil — nível LinkedIn, decisão da coordenação). "
                    "ZERO campo de renda. Cargo e empresa CRUS, sem classificação: o "
                    "vocabulário nasce do dado."),
        "o_que_este_arquivo_nao_tem": (
            "Renda: a estimativa mora em renda_por_senioridade, sem chave de pessoa, porque "
            "o valor nunca foi da pessoa — é a faixa de mercado para o nível de experiência. "
            "Headline e experiências cruas: texto livre não sai; a jornada entra curada, "
            "como a dos 50 do estudo."),
        "cursos": cursos,
    }


def _curso_do_estudo(perfil, nome):
    return next((e["curso"] for e in perfil["egressos"] if e["nome"] == nome), None)


def _curso_da_coleta(coleta, nome):
    return next((p["curso"] for p in coleta["perfis"] if p["nome"] == nome), None)


def executar(**_ignorado):
    """Aceita `hoje=` sem usar: o laço do build_report passa a competência a toda etapa."""
    saida = recorte()
    dados.gravar("recorte_cursos", saida)
    return saida


def main() -> int:
    saida = executar()
    print(f"OK — {dados.caminho('recorte_cursos')}")
    for curso, r in saida["cursos"].items():
        c = r["contagens"]
        print(f"  {curso.upper()}: identificados {c['identificados']} "
              f"(estudo {c['no_estudo_original']} + só na coleta {c['so_na_coleta']}; "
              f"confirmados na coleta {c['confirmados_pela_coleta']}), "
              f"fila {c['formandos_na_fila']}, processados {c['processados_pela_coleta']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
