#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gera a aba de DADOS ABERTOS no repo público egressos:
  - copia SÓ os JSONs seguros (agregado/anonimizado/empresa-pública) p/ egressos/dados/
  - copia o código do pipeline p/ egressos/pipeline/ com o path pessoal SANITIZADO
  - gera egressos/dados-abertos.html (índice com download + dicionário + licença + repro)

NUNCA copia: alunos.json, *_reais, egressos_result.md, genero_map, src_extensao,
horizon_pesquisa, lattes_orientacoes, outros_labs, consolidado_raw (PII / id->atributo)
e por_ano (despublicado em 2026-07-31: trajetória individual, não agregado).
A lista de liberados NÃO é a SAFE abaixo — quem decide é egressos_core.dados.
Roda a varredura de PII antes de copiar cada JSON (cruza com nomes de alunos.json) e ABORTA se achar.
"""
from __future__ import annotations

import os
import pathlib
import shutil
import sys

from egressos_core import anonimizacao, dados, deflator, io, projecao_publica
from egressos_core.deflator import Competencia
from egressos_core.paths import PUB
from egressos_core.paths import ROOT as BASE
from egressos_core.text import strip_accents

DADOS_OUT = PUB / "dados"
CODE_OUT  = PUB / "pipeline"
PERSONAL_PATH = str(BASE)

# ---- datasets liberados (arquivo, título, descrição) ----
SAFE = [
    ("analise.json",           "Análises agregadas",       "Clusters de carreira, Sankey formação→trilha→destino, distribuição por empresa (região/setor/porte), gênero (agregado), extensão, trilha no tempo, internacionalização."),
    ("consolidado.json",       "Renda estimada da coorte",  "Renda estimada AGREGADA: indicadores da coorte, curva por anos de experiência e mediana por ano civil. Nenhuma linha por pessoa."),
    ("salario_minimo.json",    "Salário mínimo por ano",   "Salário mínimo nacional 2011–2026: valor de janeiro, de dezembro, média ponderada pelos meses, reajuste do decreto, INPC do ano anterior, ganho real e valor em reais do ano-base."),
    ("ibge_series.json",       "Séries macro (IBGE/IPEADATA)","IPCA e INPC (número-índice mensal + média anual + deflatores) e o salário mínimo mensal. Base para toda correção monetária do estudo."),
    ("mapa_mundi.json",        "Contorno do mapa-múndi",   "Polígonos dos continentes (Natural Earth 110m) já projetados em coordenadas SVG, usados no mapa animado da vitrine de carreiras. Domínio público."),
    ("egressos_perfil.json",   "Perfis dos egressos",      "Nome, curso, cargo, empresa e cidade de cada egresso, mais senioridade e anos de carreira. Dado de nível LinkedIn — o que a própria pessoa publica —, divulgado por decisão da coordenação. NÃO contém renda: a estimativa é por SENIORIDADE, no arquivo ao lado."),
    ("recorte_cursos.json",    "Recorte por curso (BSI e ECA)", "Contagens de cobertura da coleta dos formandos do SIGA, distribuição CRUA e AGREGADA de cargos e empresas por curso, e a vitrine nomeada dos confirmados da coleta — nome, cargo, empresa, cidade e endereço do perfil, o mesmo nível LinkedIn dos perfis do estudo, por decisão da coordenação. NÃO contém renda."),
    ("renda_por_senioridade.json",   "Renda estimada por senioridade", "Faixa p25–mediana–p75 ESTIMADA por senioridade e trilha, com a amostra de mercado de cada uma. Nenhum salário foi coletado de ninguém: o valor é o que o mercado pagava para aquele nível de experiência, e para uma pessoa concreta pode ser maior ou menor. Sem nenhuma chave de pessoa."),
    ("cargos_ao_longo_do_tempo.json","Renda estimada por cargo, 2018–2025","Mediana de R$/mês por CARGO no mercado brasileiro (back-end, DBA, DevOps, ciência de dados...), ano a ano, a preços de hoje. Cargo é o outro eixo: senioridade é júnior/pleno/sênior, e está no arquivo ao lado. Cada resposta converte pelo câmbio do ANO dela e é deflacionada pelo IPCA. Mercado inteiro do survey — nenhuma pessoa deste estudo está aqui."),
    ("vitrine.json",           "Onde estão os egressos (nomeado)","Os perfis NOMEADOS da vitrine — nome, cargo, empresa, lugar, trilha, nível e jornada —, as empresas com dado público verificado do LinkedIn (tamanho, sede, setor, vagas) e o mapa ano a ano. Página nomeada por decisão da coordenação; dado de nível LinkedIn, que a própria pessoa publica. NÃO contém renda por pessoa em nenhuma profundidade."),
    ("panorama.json",          "Panorama da coorte (anonimizado)","Uma linha por egresso, identificado só por rótulo (A–AX): cargo atual, empregador como categoria (nacional, internacional, setor público, autônomo ou instituição pública de fomento), modalidade de trabalho, anos de carreira e a jornada completa, posição por posição. Mais o salto de cada um, do ponto de partida à renda estimada de hoje. Nome, empresa privada e cidade NÃO estão aqui."),
    ("impacto.json",           "Painel de impacto na carreira","Tudo o que a página de entrada mostra, já calculado: indicadores de impacto, renda estimada por anos de experiência (faixa p25–p75 e mediana), dispersão por trilha e por origem do empregador, fluxo formação→trilha→destino, referência do mercado brasileiro (Código Fonte), empresas por região/setor/porte, gênero e extensão. Agregado — nenhum indivíduo identificável."),
    ("marcos_de_carreira.json","Primeiro emprego por grupo de formação","Do início do curso ao primeiro emprego, por grupo (bolsa, formação sem bolsa, direto ao mercado): curva de Kaplan–Meier com intervalo de 95%, mediana, proporção já empregada na formatura, cobertura (quem tem o curso datado no perfil e por que os demais ficaram de fora) e as ressalvas. Agregado — nenhum indivíduo identificável; grupo pequeno aparece só como contagem."),
    ("trajetoria.json",        "Trajetória salarial, ano a ano","Tudo o que a página de trajetória mostra, já calculado: a série do coorte em R$, US$ e salários mínimos da época; a régua internacional; e o recorte por moeda do contracheque, com a corroboração entre edições do survey. Anonimizado — nenhuma pessoa é identificável."),
    ("so_benchmarks.json",     "Benchmarks internacionais","Medianas salariais em US$/mês por país na faixa de experiência do coorte, mediana global, série por edição do survey e — o mais relevante — respondentes do Brasil separados pela MOEDA do contracheque (R$ x US$)."),
    ("codigofonte_2026.json",  "Benchmark de mercado 2026","Faixas salariais por senioridade (Pesquisa Código Fonte)."),
    ("codigofonte_historico.json","Benchmark histórico",   "Média salarial por senioridade, série histórica."),
    ("fapes_fomento.json",     "Fomento FAPES",            "Fomento de bolsas FAPES (agregado)."),
    ("bolsas_ic_horizon.json", "Iniciação científica (Horizon)", "Quantos egressos passaram por iniciação científica segundo o Horizon (SigPesq/Ifes): com bolsa remunerada ou não, por financiador (FAPES, Ifes, CNPq) e programa (PIBIC, PIBITI, PIVIC...), e os valores mensais documentados. Só contagens — sem nome, id ou rótulo."),
    ("empresas_porte.json",    "Empresas — classificação", "Por empresa: porte/origem/setor estimados + dados VERIFICADOS do LinkedIn (headcount, sede, setor, vagas), porte_real e setor_real. Dado público de empresa."),
    ("empresas_linkedin_data.json","Empresas — dados LinkedIn","Coleta bruta por empresa via browser-use: nome oficial, tamanho, sede, setor, site, fundação, especialidades, vagas."),
    ("empresas_aliases.json",  "Empresas — nomes canônicos","Agrupamento de variantes de nome (aliases) + contagem de egressos atuais por empresa."),
    ("empresas_linkedin_urls.json","Empresas — URLs LinkedIn","Slug/URL verificada da company page no LinkedIn."),
]
# código publicado (sanitizado)
CODE_FILES = ["build_report.py","ibge_series.py","so_benchmarks.py","compute_all.py","analise.py",
              "genero.py","fapes_fomento.py","horizon_ic.py","src_extensao.py","gen_panorama.py","gen_impacto.py","gen_marcos.py",
              "mapa_base.py","gen_perfis.py","gen_vitrine.py","gen_curadoria.py","gen_trajetoria.py","gen_api.py",
              "gen_dados_abertos.py","gen_cursos.py",
              "norm_empresas.py","enrich_empresas.py","classify_empresas.py",
              "classify_mistral.py","resolve_company_urls.py","mistral_porte.py"]

# ---- glossário de campos por arquivo (o que será achado) ----
FIELDS = {
 "analise.json": "Objeto com chaves de análise: `top_tech` (tecnologias mais citadas), `clusters` "
   "(KMeans de perfis de carreira), `funcoes` (distribuição de funções), `lideranca_gestao` "
   "(nº em liderança/gestão), `sankey` (fluxo formação→trilha→destino), `intl_timeline` "
   "(% internacional por ano), `empresas` (regiao/modalidade/setor/porte agregados), `genero` "
   "(distribuição agregada), `extensao` (participação SRC/IFES, agregado), `outros_labs` "
   "(labs além do LEDS), `trilha_carreira` (início→meio→atual). Tudo AGREGADO, sem indivíduo.",
 "consolidado.json": "Objeto `{kpi, agregado, pv, por_ano_sm, ...}`. `agregado` = renda estimada por anos de "
   "experiência (p25, mediana, p75 e `n`), `pv` = o que o mercado paga hoje na mesma experiência, `por_ano_sm` = "
   "mediana da coorte por ano civil. As linhas por pessoa (`perfis[]` e `series_por_perfil`) saíram em dez/2026: a "
   "trajetória de cada rótulo bastava para descobrir a pessoa, e com ela a renda estimada.",
 "salario_minimo.json": "Objeto `{titulo, fonte_*, ano_base_deflator, notas[], por_ano[], sm_por_ano, "
   "deflator_ipca_por_ano}`. Cada item de `por_ano[]`: `ano`, `jan`/`dez` (valores vigentes), "
   "`media_ponderada` (média dos 12 meses — importa nos anos com dois valores, 2020 e 2023), "
   "`reajuste_pct` (o número do decreto: janeiro sobre o último valor vigente), "
   "`inpc_ano_anterior_pct`, `ganho_real_pct` (reajuste deflacionado pelo INPC — o índice da política "
   "de valorização), `em_reais_de_2026`. Fonte: IPEADATA `MTE12_SALMIN12` + IBGE/SIDRA.",
 "ibge_series.json": "Objeto `{ano_base, mes_base, series:{ipca, inpc, salario_minimo}}`. Cada série traz "
   "`fonte`, `url`, `unidade`, `mensal` (AAAAMM -> valor) e `media_anual`; o IPCA traz também "
   "`deflator_para_base` (multiplicador para levar R$ de um ano ao mês-base). "
   "Baixado direto de IBGE/SIDRA (IPCA tabela 1737 var 2266; INPC tabela 1736 var 2289) e IPEADATA.",
 "mapa_mundi.json": "Objeto `{viewBox, lat_range, projecao, paths[], fonte}`. `paths[]` são strings "
   "`d` de SVG já projetadas (equirretangular). Para posicionar um ponto: "
   "`x = (lon+180)/360*W`, `y = (lat_max-lat)/(lat_max-lat_min)*H`. Fonte: Natural Earth 110m (domínio público).",
 "cargos_ao_longo_do_tempo.json": "Objeto `{unidade, ano_base, edicoes[], "
   "minimo_de_respostas_por_ponto, n_respostas_por_edicao{}, cargos[]}`. Cada item de "
   "`cargos[]`: `cargo` (chave), `nome`, `pontos[]` com `{ano, real, nominal, n}`, mais "
   "`n_edicoes`, `edicoes_ausentes[]` e `variacao_pct` (real; `null` quando há um ponto só). "
   "`real` está a preços do `ano_base` (IPCA); `nominal` é o valor da época. Ano cuja amostra "
   "não chega ao mínimo NÃO vira ponto — fica em `edicoes_ausentes`, sem interpolação. "
   "`DevType` é múltipla escolha, então a soma dos `n` passa do total de respondentes. "
   "Fonte: Stack Overflow Developer Survey 2018–2025 (agregado; nenhum microdado é republicado).",
 "vitrine.json": "Objeto com o que a página nomeada publica. `perfis[]`: nome, monograma, "
   "cargo, empresa, `lugar` já legível (\"Vitória, ES\", \"Londres\"), região, trilha, nível e "
   "a jornada. Não traz o rótulo das páginas anonimizadas, de propósito. `empresas[]`: uma por empregador "
   "distinto, com tamanho, sede e setor quando há dado público verificado, e `contratando` "
   "quando havia vaga aberta na coleta. `mapa`: contorno dos continentes, os lugares com "
   "coordenada e, para cada ano, quantas pessoas estavam em cada um — mais "
   "`mapa_sem_ponto`, que diz quantas NÃO viraram ponto, porque \"Remoto\" e \"Brasil\" no "
   "centro geográfico do país afirmariam o que o dado não diz. Renda por pessoa não existe "
   "neste arquivo: a estimativa vive atrelada a cargo, em renda_por_senioridade.",
 "panorama.json": "Objeto com o que a página de panorama publica. `coorte[]`: uma pessoa por "
   "entrada, com `rotulo` no lugar do nome (o mesmo em `analise.json`, e em nenhum "
   "arquivo com nome ou com renda). `empregador_atual` é CATEGORIA, nunca o nome de "
   "uma empresa privada; instituição pública de fomento aparece pelo nome porque tem centenas "
   "de bolsistas e não identifica ninguém. `modalidade` no lugar da cidade. "
   "`experiencias[]`: cada posição com `de`/`ate` (o `ate` já resolvido para a data de "
   "referência quando está em curso, e `em_curso` dizendo qual é o caso), `duracao` legível, "
   "`area` e a `familia` dela — a família é o que ganha cor no gráfico, porque onze matizes "
   "numa linha do tempo de 349 barras não se distinguem. `eixo`: o intervalo do gráfico, "
   "derivado do dado; a página antiga o tinha cravado e recortava 13 experiências anteriores "
   "a 2012 sem avisar. `salto[]`: do ponto de partida à renda estimada de hoje, ordenado pelo "
   "multiplicador, com `salto_fora` dizendo quantos ficaram de fora e por quê.",
 "marcos_de_carreira.json": "Objeto com os marcos de carreira por grupo. `corte`: mês de referência "
   "(AAAA-MM). `limites`: n mínimo do grupo, célula mínima, mínimo em risco e método. `grupos[]`: "
   "quantas pessoas há em cada grupo (o `pendente` só conta, não entra em comparação). "
   "`ressalvas[]`: `codigo`, `titulo` e `texto` de cada ressalva. `primeiro_emprego`: `cobertura[]` "
   "(do grupo, quantas têm o curso datado no perfil e quantas ficaram de fora, por motivo), "
   "`por_grupo[]` (curva mensal de quem já chegou ao primeiro emprego, com IC 95%, mediana em meses, "
   "censurados e quem já trabalhava antes do curso; grupo pequeno traz só `motivo` e `n`), "
   "`na_formatura[]` (quantos já trabalhavam na formatura, com IC de Wilson) e "
   "`efeito_minimo_detectavel_pp[]` (a menor diferença que o tamanho dos grupos permite distinguir).",
 "impacto.json": "Objeto com o que a página de entrada publica. `indicadores[]`: valor e "
   "rótulo de cada indicador de topo — o rótulo é parte do dado, porque o número sozinho fica "
   "sem unidade e sem ressalva. `por_experiencia[]`: por ano de carreira, `lo`/`hi` (p25–p75), "
   "`med` e `n`. `por_experiencia_hoje[]`: o que o mercado de HOJE paga por aquela "
   "experiência — a segunda linha do gráfico. `dispersao[]`: mínimo, quartis e máximo por "
   "trilha e por origem do empregador, porque a mediana sozinha esconde a variação. `fluxo`: "
   "colunas e ligações de formação→trilha→destino. `mercado_br`: a referência nacional "
   "(Pesquisa Código Fonte) por senioridade, contrato, região e linguagem, mais a série "
   "histórica. `achados[]` e `ressalvas[]`: a leitura e os limites, com os números vindos do "
   "dado em vez de escritos no texto. `genero`: agregado, com o método de inferência "
   "declarado. Nenhum indivíduo aparece.",
 "trajetoria.json": "Objeto com o que a página de trajetória publica. `serie[]`: por ano, "
   "`med_nominal`, `med_real`, `em_sm` (salários mínimos da época), `usd` (convertido pelo "
   "câmbio DAQUELE ano) e `n`. Nenhuma trajetória individual. "
   "`regua[]`: comparação "
   "internacional em US$, com o `papel` de cada barra (pais, brasil, coorte, global, cenario, "
   "referencia). `corroboracao_por_edicao[]`: o mesmo corte medido em edições independentes, "
   "que é como se responde \"o número de 2023 ainda vale?\" sem projetar. "
   "`premio_internacional`: o prêmio de +6% que o modelo calcula, e por que ele é artefato.",
 "so_benchmarks.json": "Objeto `{edicao_referencia, filtros, global_usd_mes, por_pais[], "
   "por_moeda_brasil[], serie_anual[]}`. `por_pais[]`: `pais`, `usd_mes` (mediana), `n`. "
   "`por_moeda_brasil[]`: por faixa de experiência, `brl_usd_mes` e `usd_usd_mes` — respondentes DO "
   "BRASIL que declaram salário em real vs. em dólar — com `n` de cada lado e a `razao`. "
   "`serie_anual[]`: mediana US$/mês por edição, para Brasil, global e EUA. "
   "Fonte: Stack Overflow Developer Survey 2018–2023 (agregado; nenhum microdado é republicado).",
 "codigofonte_2026.json": "Faixas salariais por senioridade no mercado BR (Pesquisa Código Fonte 2026).",
 "codigofonte_historico.json": "Média salarial por senioridade, série histórica (Código Fonte).",
 "fapes_fomento.json": "Fomento de bolsas FAPES recebido pela coorte (valores agregados).",
 "bolsas_ic_horizon.json": "Objeto agregado: `n_coorte`, `n_com_ic`, `n_com_bolsa_remunerada`, "
   "`n_so_voluntaria_ou_cancelada`, `em_tech`, `por_financiador_remunerada` e `por_programa` (pessoas, "
   "não bolsas), `fapes_ic` (via IC do fomento FAPES e sobreposição com o de projeto), "
   "`homonimos_descartados`, `valores_documentados[]` (`programa`, `financiador`, `valor_mensal` modal, "
   "`n_bolsas` na base inteira do Ifes). Fonte: Horizon, dados abertos (CC BY 4.0).",
 "empresas_porte.json": "Objeto `{nomeEmpresa: {...}}`. Campos: `porte`/`origem`/`setor`/`funcionarios` "
   "(estimativa por nome, Mistral) + VERIFICADOS do LinkedIn quando houver: `nome_oficial`, "
   "`headcount_linkedin` (faixa de funcionários), `hq_local` (sede), `industry_linkedin` (setor LinkedIn), "
   "`website`, `founded` (ano), `specialties`, `contratando` (bool), `politica_remoto`, `slug`; "
   "derivados: `porte_real` (banda de headcount), `setor_real` (taxonomia via Mistral), `fonte`, `verificado_em`. "
   "Dado PÚBLICO de empresa (sem vínculo a pessoa).",
 "empresas_linkedin_data.json": "Objeto `{nomeEmpresa: {...}}` — coleta bruta via browser-use da company page: "
   "`nome_oficial`, `industry_linkedin`, `headcount_linkedin`, `hq_local`, `website`, `founded`, "
   "`specialties`, `politica_remoto`, `contratando`, `slug`, `verificado_em`.",
 "empresas_aliases.json": "Objeto `{nomeCanonico: {aliases[], atual (bool), n_egressos_atual (contagem)}}` — "
   "agrupa variantes de nome da mesma empresa.",
 "empresas_linkedin_urls.json": "Objeto `{nomeEmpresa: {url, slug, confianca, via}}` — URL verificada da company page.",
}

# ---- campos que só existem quando há quem não tem emprego atual (spec 015) ----
# Cada texto acrescenta ao que o arquivo já dizia. Os campos de contagem só aparecem quando passam de zero; os que
# descrevem o emprego de hoje podem vir nulos para quem não tem emprego atual (nenhuma categoria é presumida).
NOVOS_CAMPOS_015 = {
 "analise.json": "Quando há egressos sem emprego atual (em especialização, ou com a posição não informada): "
   "`insights.sem_emprego_atual` (quantos são) e `insights.em_especializacao` (os que estão em especialização "
   "vigente e seguem em tecnologia); só existem quando a contagem passa de zero. Em `rows[]`, os campos que "
   "descrevem o emprego de hoje (`trilha`, `exterior`, `origem`, `senioridade`, `area_atual`, `med_atual`, "
   "`cluster`) podem vir nulos para essas pessoas. As contagens do emprego de hoje têm por base o total menos "
   "`sem_emprego_atual`.",
 "impacto.json": "Quando há egressos sem emprego atual: `coorte.sem_emprego_atual` e `coorte.em_especializacao`, "
   "só quando passam de zero. Os indicadores de liderança e de empregador internacional têm por base o total "
   "menos `sem_emprego_atual`; \"seguem em tecnologia\" vem da decisão registrada de cada pessoa.",
 "panorama.json": "Quando há egressos sem emprego atual: `indicadores.sem_emprego_atual` e "
   "`indicadores.em_especializacao`, só quando passam de zero. Em `coorte[]`, `cargo_atual`, `empregador_atual`, "
   "`origem`, `modalidade`, `area_atual` e `area_atual_nome` podem vir nulos para essas pessoas; o tempo de "
   "carreira delas conta só os empregos passados. `salto_fora.n` não inclui quem não tem emprego atual.",
 "trajetoria.json": "Quando há egressos sem emprego atual: `internacional.sem_emprego_atual`, só quando passa de "
   "zero; `internacional.total` tem por base o total menos essa contagem.",
 "vitrine.json": "Quando há egressos sem emprego atual: `indicadores.sem_emprego_atual`, só quando passa de zero, "
   "e `posicao_atual` em `perfis[]`, só nessas pessoas: `{\"tipo\": \"especializacao\", \"nivel\": ...}` "
   "(o nível pode ser nulo) ou `{\"tipo\": \"nao_informada\"}`. Em `perfis[]`, `cargo`, `empresa`, `lugar`, "
   "`regiao`, `pais`, `bandeira`, `trilha`, `nivel` e os campos `*_do_empregador` podem vir nulos para essas "
   "pessoas.",
 "recorte_cursos.json": "Quando há egressos sem emprego atual no estudo: `cursos.<curso>.contagens."
   "sem_emprego_atual`, só quando passa de zero (`contagens.sem_emprego_atual`). Quem está nessa situação não "
   "entra nas distribuições de cargo e empresa. A coleta dos formandos não muda.",
 "egressos_perfil.json": "Quando a pessoa não tem emprego atual: `posicao_atual` em `egressos[]`, só nela: "
   "`{\"tipo\": \"especializacao\", \"nivel\": ...}` (o nível pode ser nulo) ou "
   "`{\"tipo\": \"nao_informada\"}`; `cargo_atual`, `empresa_atual`, `local_atual`, `area_atual`, "
   "`area_atual_nome`, `senioridade` e `na_empresa_atual_desde` em `egressos[]` podem vir nulos.",
}
_DESCRICAO_NA_LISTA = {arquivo: desc for arquivo, _titulo, desc in SAFE}
for _arquivo, _texto in NOVOS_CAMPOS_015.items():
    FIELDS[_arquivo] = f"{FIELDS.get(_arquivo, _DESCRICAO_NA_LISTA[_arquivo])} {_texto}"

def schema_str(d):
    if isinstance(d, list):
        keys = list(d[0].keys()) if d and isinstance(d[0], dict) else []
        return f"lista com {len(d)} itens" + (f"; cada item: `{', '.join(keys)}`" if keys else "")
    if isinstance(d, dict):
        vals = list(d.values())
        if vals and isinstance(vals[0], dict):
            return f"objeto com {len(d)} chaves; cada valor: `{', '.join(list(vals[0].keys()))}`"
        return f"objeto com {len(d)} chaves: `{', '.join(list(d.keys())[:14])}`"
    return "—"

def executar(*, hoje: Competencia) -> list[dict]:   # noqa: ARG001
    """Copia os JSON liberados e o código sanitizado, e regrava o `llms.txt`.

    `hoje` não é usado: o que sai daqui são os datasets como o pipeline os deixou. Ver o
    contrato das etapas.

    Devolve o manifesto dos datasets copiados.
    """
    # ---- PII sweep (aborta se achar nome real) ----
    al = dados.cadastro()
    al = al if isinstance(al, list) else (al.get("alunos") or list(al.values())[0])
    NAMES = {strip_accents(a.get("nome","")).lower().strip() for a in al if a.get("nome")}
    NAMES = {n for n in NAMES if n}
    # A vitrine nomeada é exceção AUTORIZADA: nome, cargo, empresa e cidade são dado de nível
    # LinkedIn, que a própria pessoa publica, e a coordenação decidiu divulgar. A varredura de nomes
    # não se aplica a ela — se aplicasse, ela nunca publicaria.
    #
    # Mas exceção sem portão é buraco. O que torna a vitrine aceitável não é a autorização sozinha:
    # é ela NÃO TER RENDA. O número de renda nunca foi da pessoa (é a faixa de mercado para a
    # experiência dela), e foi juntar as duas coisas no mesmo registro que fez analise.json publicar
    # nome + empresa + cargo + salário estimado. Então a exceção vem com verificação própria, que
    # roda a cada publicação — não só na suíte.
    # Cada arquivo nomeado guarda as pessoas sob uma chave diferente — daí o mapa em vez de
    # um conjunto. Sem a chave certa, o portão de renda leria uma lista vazia e aprovaria por
    # ausência: o modo de falha que o próprio portão existe para impedir. `"*"` significa
    # "varra o documento INTEIRO": o recorte tem uma vitrine por curso, aninhada, e apontar
    # uma delas deixaria a outra sem portão.
    VITRINE_NOMEADA = {"egressos_perfil.json": "egressos", "vitrine.json": "perfis",
                       "recorte_cursos.json": "*"}
    CHEIRO_DE_RENDA = ("salario", "renda", "med_atual", "med_ini", "remunera", "p25", "p75",
                       "mediana", "cresc", "brl", "usd", "valor")


    def _chaves_de_dinheiro(no):
        """Toda chave com cheiro de dinheiro, em QUALQUER profundidade.

        Recursivo porque a versão rasa deixava passar o caso real: `bolsa_valor_mensal` mora dentro
        de `experiencias[]`, não no topo do registro da pessoa. Portão que só olha o primeiro nível
        dá a impressão de proteger e não protege.
        """
        achadas = set()
        if isinstance(no, dict):
            for chave, valor in no.items():
                if any(t in chave.lower() for t in CHEIRO_DE_RENDA):
                    achadas.add(chave)
                achadas |= _chaves_de_dinheiro(valor)
        elif isinstance(no, list):
            for item in no:
                achadas |= _chaves_de_dinheiro(item)
        return achadas



    def renda_em_registro_de_pessoa(caminho, chave):
        """Chaves de dinheiro dentro dos registros da vitrine. Vazio = pode publicar.

        `chave` é onde a lista de pessoas mora no arquivo (`egressos` num, `perfis` no outro).
        Ela é obrigatória de propósito: com um valor padrão, um arquivo novo cuja lista se
        chame outra coisa passaria pelo portão sem nada ter sido verificado.
        """
        conteudo = io.load_json(caminho)
        pessoas = conteudo if chave == "*" else conteudo.get(chave)
        if not pessoas:
            raise RuntimeError(
                f"ABORT: {caminho.name} é vitrine nomeada e não tem registros em "
                f"{chave!r}. O portão de renda não roda sobre lista vazia — corrija a chave.")
        return sorted(_chaves_de_dinheiro(pessoas))


    def pii_hits(caminho):
        if caminho.name in VITRINE_NOMEADA:
            return []                       # nome é a decisão; o portão dela é o de renda
        # `errors="ignore"` de propósito: a varredura tem de olhar QUALQUER arquivo liberado,
        # inclusive um que não seja utf-8 limpo. Parar por decodificação aqui seria deixar de
        # varrer justamente o arquivo estranho.
        bruto = caminho.read_text(encoding="utf-8", errors="ignore")
        return [n for n in NAMES if n and n in strip_accents(bruto).lower()]

    DADOS_OUT.mkdir(parents=True, exist_ok=True)

    # Quem DECIDE o que pode ser publicado é o catálogo (egressos_core.dados). A lista SAFE acima
    # ficou sendo só apresentação — título, descrição e a ORDEM das linhas da página. Antes, a
    # fronteira de privacidade eram duas listas escritas à mão (a SAFE e o "NUNCA copia" do
    # docstring) que precisavam concordar, e nada verificava que concordavam.
    _NOME_POR_ARQUIVO = {ds.arquivo.removeprefix("data/"): ds.nome for ds in dados.CATALOGO.values()}
    _do_catalogo = {dados.caminho(n).name for n in dados.publicaveis()}
    _declarados = {fn for fn, *_ in SAFE}
    if _do_catalogo != _declarados:
        raise RuntimeError(
            "ABORT: catálogo e SAFE divergem — "
            f"só no catálogo: {sorted(_do_catalogo - _declarados)}; "
            f"só na SAFE: {sorted(_declarados - _do_catalogo)}. "
            "Classifique em egressos_core.dados antes de publicar."
        )

    # O que sai é a PROJEÇÃO pública, não o arquivo interno: nome, rótulo e renda nunca se encontram lá fora. A trava
    # roda sobre o conjunto inteiro antes da primeira gravação, porque o elo se forma ENTRE arquivos.
    publicos = {_NOME_POR_ARQUIVO[fn]: projecao_publica.publico(_NOME_POR_ARQUIVO[fn], dados.ler(_NOME_POR_ARQUIVO[fn]))
                for fn, *_ in SAFE}
    ordem = dados.ordem_de_anonimizacao()
    nome_de = {a["id"]: a["nome"] for a in al}
    elos = projecao_publica.ligacoes(publicos, nomes_na_ordem=[nome_de[i] for i in ordem if i in nome_de],
                                     rotulos=anonimizacao.rotulos(ordem))
    if elos:
        raise RuntimeError(f"ABORT: os dados abertos ligariam nome, rótulo e renda: {elos}. NÃO publicar.")

    manifest = []
    for fn, titulo, desc in SAFE:
        nome = _NOME_POR_ARQUIVO[fn]
        dados.exige_publicavel(nome)      # portão: dataset pii ou interno para aqui
        src = dados.caminho(nome)
        hits = pii_hits(src)
        if hits:
            raise RuntimeError(f"PII em {fn}: {hits[:3]} — NÃO publicar")
        if fn in VITRINE_NOMEADA:
            com_renda = renda_em_registro_de_pessoa(src, VITRINE_NOMEADA[fn])
            if com_renda:
                raise RuntimeError(
                    f"ABORT: {fn} é a vitrine NOMEADA e ganhou campo de renda: {com_renda}. "
                    "Renda por pessoa é estimativa que a metodologia não mede no indivíduo — ela "
                    "vai em renda_por_senioridade.json, atrelada ao cargo. NÃO publicar.")
        d = publicos[nome]
        if nome in projecao_publica.PROJETADOS:
            io.dump_json(DADOS_OUT/fn, d, dados.CATALOGO[nome].formato)
        else:
            shutil.copy2(src, DADOS_OUT/fn)
        n = len(d) if isinstance(d, (list, dict)) else 0
        manifest.append({"file": fn, "titulo": titulo, "desc": desc,
                         "kb": round(os.path.getsize(DADOS_OUT/fn)/1024, 1),
                         "itens": n, "tipo": "lista" if isinstance(d, list) else "objeto",
                         "campos": FIELDS.get(fn, desc), "schema": schema_str(d)})

    # ---- código sanitizado ----
    CODE_OUT.mkdir(parents=True, exist_ok=True)
    code_manifest = []
    # Dois diretórios: `pipeline/` e `old/pipeline/`. Os geradores de HTML e o QA foram para
    # `old/` na fatia A da spec 005 — continuam rodando e continuam sendo o código que produz o
    # site, então continuam publicados. Ver old/README.md.
    # `old/pipeline/` saiu: os dois últimos moradores (`gen_nav.py` e `gen_vitrine.py`) morreram
    # na fatia F, quando a última página migrou para Astro. Ver old/README.md.
    DIRS_DE_CODIGO = [BASE/"pipeline"]
    for cf in CODE_FILES:
        src = next((d/cf for d in DIRS_DE_CODIGO if (d/cf).exists()), None)
        if src is None:
            # ABORTA em vez de pular. O `continue` silencioso que estava aqui fez seis scripts
            # sumirem da publicação quando eles mudaram de diretório — e o único sinal foi a
            # contagem no fim, que ninguém compara com nada.
            raise RuntimeError(
                f"ABORT: {cf} está em CODE_FILES e não foi encontrado em "
                f"{', '.join(str(d.relative_to(BASE)) for d in DIRS_DE_CODIGO)}. "
                "Se o arquivo foi apagado, tire-o da lista; se mudou de lugar, acrescente o "
                "diretório novo. Sumir da publicação em silêncio, não."
            )
        # Saneamento do código publicado: tira qualquer caminho da máquina de quem gerou.
        # Derivado de BASE, não escrito à mão — um literal aqui volta a prender o pipeline a
        # um usuário (princípio IV da constituição) e falha calado na máquina de outra pessoa.
        code = src.read_text(encoding="utf-8").replace(PERSONAL_PATH, "/caminho/para/salario")
        code = code.replace(str(BASE.parent), "/caminho/para")                  # src_etl/horizon/etc
        code = code.replace(str(pathlib.Path.home()), "/caminho/para/usuario")  # qualquer resto
        (CODE_OUT/cf).write_text(code, encoding="utf-8")
        code_manifest.append({"file": cf, "kb": round(os.path.getsize(src)/1024, 1)})

    # ---- HTML: NÃO SAI MAIS DAQUI ----
    #
    # A página `dados-abertos.html` passou a ser gerada pelo Astro na fatia B da spec 005:
    # `packages/egressos-site/app/src/pages/dados-abertos.astro`. Este script continua fazendo o
    # que só ele faz — copiar os JSON liberados e o código sanitizado para o repositório público,
    # e rodar a varredura de PII em cada arquivo antes de copiar.
    #
    # O que a migração corrigiu, além do CSS duplicado: a constante `SAFE` acima era a TERCEIRA
    # lista de datasets publicáveis do projeto, escrita à mão, ao lado do catálogo e do
    # "NUNCA copia" do docstring. A página em Astro deriva a lista de `dados.publicaveis()` —
    # dataset novo aparece sozinho, despublicado some sozinho.
    #
    # O portão REPROVA se esta página aparecer nas duas origens (aqui e em `site/`), então
    # escrever daqui de novo não passa despercebido.

    # Estes três valores serviam à página E ao llms.txt. A página saiu daqui na fatia B; o
    # llms.txt continua, então eles continuam.
    _terceiros = dados.licencas_de_terceiros()
    try:
        _api = io.load_json(PUB / "api" / "index.json")["endpoints"]
    except (OSError, KeyError, ValueError):
        _api = []
    total_kb = round(sum(m["kb"] for m in manifest), 1)

    # ---- llms.txt (llmstxt.org) — índice legível por LLM, dicionário por arquivo ----
    CODE_DESC = {
     "build_report.py": "orquestra o pipeline inteiro (roda todos os passos + QA/PII); `--publish` copia p/ os sites",
     "compute_all.py": "série salarial: cruza perfis × mercado (Stack Overflow) × câmbio × IPCA × salário mínimo → consolidado.json",
     "ibge_series.py": "baixa IPCA e INPC (IBGE/SIDRA) e o salário mínimo (IPEADATA) → salario_minimo.json + ibge_series.json",
     "so_benchmarks.py": "extrai do Stack Overflow as medianas em US$ por país e o corte por moeda do contracheque → so_benchmarks.json",
     "mapa_base.py": "baixa o Natural Earth 110m e converte em paths SVG projetados -> mapa_mundi.json",
     "gen_trajetoria.py": "monta o dataset da trajetória: série do coorte em R$/US$/salários mínimos, régua internacional e recorte por moeda. A conta vem de egressos_core.trajetoria; quem mostra é a página em Astro",
     "gen_api.py": "gera a API estática em egressos/api/ (endpoints anonimizados + índice)",
     "analise.py": "clusters, sankey, gênero, empresas, trilha, internacionalização → analise.json",
     "genero.py": "inferência de gênero OFFLINE (gender-guesser + heurística PT-BR) → genero_map (privado)",
     "fapes_fomento.py": "agrega fomento de bolsas FAPES → fapes_fomento.json",
     "horizon_ic.py": "cruza a coorte com as orientações com bolsa do Horizon (SigPesq) e agrega → bolsas_ic_horizon.json (só contagens)",
     "src_extensao.py": "cruza egressos × base oficial de extensão SRC/IFES (privado, por nome)",
     "gen_marcos.py": "monta o dataset dos marcos de carreira por grupo de formação: tempo do início do curso ao primeiro emprego (Kaplan–Meier), proporção empregada na formatura, cobertura e ressalvas. A conta vem de egressos_core.marcos; quem mostra é a página em Astro",
     "gen_impacto.py": "monta o dataset do painel de impacto: indicadores, renda por experiência, dispersão, fluxo de formação, referência nacional, empresas, gênero e extensão. Projeção do consolidado + análise; quem mostra é a página em Astro",
     "gen_panorama.py": "monta o panorama anonimizado da coorte (A–AX): rótulo no lugar do nome, empregador como categoria, cidade reduzida a modalidade. A anonimização em si vive em egressos_core.panorama, com teste de vazamento",
     "gen_perfis.py": "vitrine nomeada (sem renda) e faixa de renda por cargo (sem nome), em dois arquivos",
     "gen_curadoria.py": "grava o relatório interno das correções de curadoria (resultado por operação, sem nenhum dado pessoal) e o contrato do catálogo",
     "gen_vitrine.py": "monta o dataset da vitrine nomeada 'Onde estão os egressos': perfis, empresas verificadas e mapa ano a ano",
     "gen_cursos.py": "recorte por curso (BSI/ECA): contagens da coleta e distribuição crua de cargos/empresas — sem nome, sem renda",
     "norm_empresas.py": "normaliza nomes de empresa e agrupa variantes → empresas_aliases.json",
     "enrich_empresas.py": "browser-use no LinkedIn: headcount/sede/setor/vagas por empresa (dado público)",
     "classify_empresas.py": "deriva porte_real (headcount) + setor_real (regras) por empresa",
     "classify_mistral.py": "refina setor_real via Mistral (industry+specialties, dado público)",
     "resolve_company_urls.py": "resolve a URL LinkedIn da empresa via dork de busca (sem login)",
     "mistral_porte.py": "classifica porte/setor por NOME de empresa (fallback; só nome público)",
     "gen_dados_abertos.py": "gera esta aba de dados abertos (copia JSON seguros + código sanitizado + llms.txt)",
    }
    L = []
    L.append("# Egressos de TI — IFES Campus Serra · Dados abertos\n")
    L.append("> Estudo longitudinal de carreira dos egressos de TI do IFES Campus Serra (coorte de 50, "
             "modelo salarial de 49). Reúne trajetória profissional, renda estimada vs. mercado, e o papel "
             "de ensino/pesquisa/extensão. Todos os dados aqui são **agregados, por rótulo (coorte A–AX) ou perfis públicos nomeados**; "
             "dados de empresa são **informação pública** (LinkedIn/registros). Nenhum arquivo liga renda a uma pessoa ou a um rótulo.\n")
    if _terceiros:
        L.append("Licença de dado de terceiro: alguns datasets são derivados de fontes externas com "
                 "licença própria, que continua valendo para quem baixar daqui. Cada arquivo traz a "
                 "sua no campo `licenca`: "
                 + " · ".join(f"`{t['arquivo']}` = {t['licenca']}"
                              + (f" (atribuição: {t['atribuicao']})" if t["atribuicao"] else "")
                              for t in _terceiros) + "\n")
    # A frase antiga dizia "Nomes de pessoa nunca são publicados", e isso deixou de ser verdade no
    # dia em que a vitrine nomeada foi autorizada — `egressos_perfil.json` e `vitrine.json`
    # publicam nome. Uma declaração de privacidade que o próprio diretório contradiz é pior que
    # nenhuma: quem lê por máquina acredita nela. O que se afirma agora é o que os portões de fato
    # garantem — nome só nos dois arquivos nomeados, nunca ao lado de renda, e nunca enviado a
    # serviço externo de IA.
    L.append(
        "Licença: dados CC BY 4.0 · código MIT. Nome de pessoa aparece em DOIS arquivos — "
        + " e ".join(f"`{fn}`" for fn in sorted(VITRINE_NOMEADA))
        + " —, por decisão da coordenação, e é dado de nível LinkedIn: cargo, empresa e cidade que a "
        "própria pessoa publica, mais o endereço do perfil de onde isso vem. Nenhum dos dois tem "
        "renda por pessoa, e nenhum outro dataset traz nome, slug ou identificador do cadastro. "
        "Nome nunca é enviado a serviço externo de IA. Site experimental (dados preliminares).\n")
    L.append("## Páginas\n")
    L.append("- [Onde estão os egressos](egressos-carreiras.html): vitrine de carreiras — perfis, empresas, países, jornada.")
    L.append("- [Impacto na carreira](index.html): visão executiva — renda estimada vs. mercado (anonimizado).")
    L.append("- [Trajetória salarial](trajetoria_salarial.html): trajetória ano a ano, renda em salários mínimos da época e comparação com o mercado mundial de devs em US$.")
    L.append("- [Panorama por egresso](dashboard_alunos.html): linha do tempo e cards anonimizados (A–AX).")
    L.append("- [Metodologia](metodologia.html): fontes, ETL, cálculo salarial, QA e ressalvas.")
    L.append("- [Dados abertos](dados-abertos.html): esta página (download de JSON + código).\n")
    L.append("## API estática (JSON por endpoint)\n")
    L.append("Índice legível por máquina: [api/index.json](api/index.json). Sem chave e sem limite — "
             "arquivos estáticos regerados a cada atualização. Use quando quiser um recorte; use os "
             "datasets abaixo quando quiser tudo.\n")
    for e in _api:
        L.append(f"- [{e['endpoint']}]({e['endpoint']}) — {e['descricao']}")
    L.append("\n## Datasets (JSON) — o que há em cada arquivo\n")
    for m in manifest:
        L.append(f"- [{m['file']}](dados/{m['file']}) — **{m['titulo']}**. {m['campos']} _(estrutura: {m['schema']}; {m['itens']} itens, {m['kb']} KB)_")
    L.append("\n## Código do pipeline (Python)\n")
    L.append("Reprodução: `python build_report.py` (gera os datasets e valida) · o site é Astro "
             "(`packages/egressos-site/app/`): `make site-build` gera `site/`, `make site-portao` "
             "verifica a saída e `make site-publica` copia o que foi aprovado.\n")
    for c in code_manifest:
        L.append(f"- [{c['file']}](pipeline/{c['file']}) — {CODE_DESC.get(c['file'],'script do pipeline')}")
    L.append("\n## Privacidade\n")
    L.append("- Publicado: coorte por rótulo (A–AX), sem renda; perfis nomeados de nível LinkedIn, sem rótulo e sem renda; dados públicos de empresa; código.")
    L.append("- NUNCA publicado: renda por pessoa ou por rótulo, ligação entre rótulo e nome, mapas id→atributo (gênero, extensão, pesquisa).")
    L.append("- O portão de publicação (`egressos_site.portao`, cláusula P2) varre a saída inteira\n  contra o cadastro e bloqueia se qualquer nome real vazar.")
    (PUB/"llms.txt").write_text("\n".join(L) + "\n", encoding="utf-8")

    print(f"OK: {len(manifest)} datasets ({total_kb} KB) -> {DADOS_OUT}")
    print(f"    llms.txt -> {PUB/'llms.txt'}")
    print(f"    {len(code_manifest)} scripts -> {CODE_OUT}")
    print("    página dados-abertos.html -> gerada pelo Astro (site/), não daqui")
    return manifest


def main() -> int:
    executar(hoje=deflator.data_referencia(dados.ler("ibge_series")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
