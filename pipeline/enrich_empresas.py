"""
Enriquece dados de EMPRESA via browser-use (Chrome logado no LinkedIn) — passo 2.

Reusa o esqueleto de busca_egressos.py: Browser.from_system_chrome, login-gate,
pacing 25-55s, Agent(use_vision=False), navegar-direto-depois-Agent.
Só lê company pages (dado PÚBLICO de empresa) — nenhum nome de egresso é usado aqui.

Para cada empresa canônica (empresas_aliases.json): abre a busca de EMPRESAS do LinkedIn,
entra na company page certa, lê a aba "Sobre" (headcount, sede, setor, site, especialidades)
e a aba de vagas (contratando? política remoto). Faz MERGE em empresas_porte.json e grava
o slug em empresas_linkedin_urls.json (a vitrine passa a linkar a URL verificada).

PROTEÇÃO DA CONTA (spec 006, emenda 2026-11-10)
  Páginas de empresa também gastam a SUA conta do LinkedIn. Este script divide com
  `busca_perfis.py` o registro de acessos, a trava (nunca navegam ao mesmo tempo), o orçamento de
  24 h / 7 dias (que depende da idade da conta: BUSCA_CONTA_CRIADA_EM no .env), o ritmo por
  minuto, o intervalo mínimo entre rodadas e a quarentena. Recusa começar sob quarentena ou sem
  orçamento, SEM abrir navegador, com a mesma mensagem e os mesmos códigos de saída (2 .env
  inválido, 3 outra execução navegando, 4 recusa, 5 verificação, 6 login esgotado, 7 medição
  perdida). Ao primeiro sinal de verificação ou de login depois de logado, para e abre a
  quarentena; a empresa dessa hora NÃO é gravada como "não encontrada". A busca de empresas só é
  tentada se o orçamento ainda comporta mais um item; senão a empresa fica pendente para a próxima
  rodada. Veja o consumo com `busca_perfis.py --consumo`. Nada aqui disfarça a automação.

Uso:  (Chrome logado no LinkedIn)
  uv run --group crawler python pipeline/enrich_empresas.py --limit 2      # teste
  uv run --group crawler python pipeline/enrich_empresas.py                # empregadores ATUAIS
  uv run --group crawler python pipeline/enrich_empresas.py --all          # todas
  uv run --group crawler python pipeline/enrich_empresas.py --url <.../company/slug/about/>
"""
import asyncio
import datetime
import glob
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
from urllib.parse import quote

#: Telemetria do browser-use desligada ANTES do import (ver `busca_perfis.py`).
os.environ.setdefault("ANONYMIZED_TELEMETRY", "false")

from browser_use import Agent, Browser  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from egressos_core.paths import ESTADO_COLETA  # noqa: E402
from egressos_core.paths import ROOT as BASE  # noqa: E402
from egressos_core.protecao_conta import Desfecho, Efeito, Passada  # noqa: E402
from egressos_core.text import slug_linkedin  # noqa: E402

# A proteção mora na raiz do repositório (`protecao_coleta.py`, `coleta_vigiada.py`) e este script
# roda de `pipeline/`: sem isto o `import` só funcionaria a partir da raiz.
sys.path.insert(0, str(BASE))
from busca_perfis import abre_browser  # noqa: E402  (Browser sem solucionador de captcha, D16)
from busca_perfis import par_mistral_anthropic as monta_llms  # noqa: E402  (Mistral + reserva Anthropic)
from coleta_vigiada import (  # noqa: E402,F401  (LOGIN_MARK e logged_in: uma só cópia)
    LOGIN_MARK,
    ResultadoItem,
    inicia_coleta,
    laco_vigiado,
    logged_in,
    relogio_utc,
    roda_item_vigiado,
)


def sweep_browseruse_temp(older_than=90):
    """browser-use copia o profile inteiro (~115MB) por sessão e NÃO limpa no kill().
    Remove as cópias órfãs (não tocadas há >older_than s) pra não estourar o disco."""
    now = time.time(); freed = 0
    for d in glob.glob(os.path.join(tempfile.gettempdir(), "browser-use-user-data-dir-*")):
        try:
            if now - os.path.getmtime(d) > older_than:
                shutil.rmtree(d, ignore_errors=True); freed += 1
        except OSError:
            pass
    if freed:
        print(f"  [limpeza] removidos {freed} profiles temporários órfãos")

load_dotenv(str(BASE / ".env"))

SCRIPT = "enrich_empresas.py"
PACING = (45, 75)   # pacing maior: alivia rate-limit do LLM + LinkedIn


#: O relógio da execução. Nome de módulo e não função fixa para o teste trocar por um falso.
def RELOGIO():  # noqa: N802
    return relogio_utc()


ALIASES = BASE / "data" / "empresas_aliases.json"
PORTE   = BASE / "data" / "empresas_porte.json"
URLS    = BASE / "data" / "empresas_linkedin_urls.json"
DATA    = BASE / "data" / "empresas_linkedin_data.json"   # bruto por empresa

def search_url(nome):
    return f"https://www.linkedin.com/search/results/companies/?keywords={quote(nome)}"

# slugs corretos p/ nomes ambíguos/genéricos (senão o chute pega a empresa ERRADA)
SLUG_OVERRIDE = {
    "Neon": "neon-pagamentos",              # fintech BR (não a advertising UK)
    "Mercado Livre": "mercadolibre",
    "MongoDB": "mongodb",
    "BTG Pactual": "btgpactual",
    "Pottencial": "pottencial-seguradora",
    "Coru": "coru-brasil",
    "velv": "wearevelv",
}




def is_empty(parsed):
    """True se o parse não trouxe nenhum campo útil (slug errado / About vazia)."""
    if not parsed:
        return True
    keys = ("headcount_linkedin", "hq_local", "industry_linkedin", "website")
    return not any(parsed.get(k) for k in keys)

def task(nome):
    # sem URL literal no texto (browser-use navega pra 1ª URL do prompt)
    return f"""
Você JÁ está na página de resultados de EMPRESAS do LinkedIn para "{nome}". NÃO use a barra de busca,
NÃO use DuckDuckGo/Google, NÃO envie mensagens/convites.

PASSO 1 — Escolher a empresa certa: clique no resultado cujo nome bate com "{nome}". Se houver
vários, prefira o de mesmo país/UF dos egressos capixabas (Espírito Santo/Brasil) quando fizer
sentido, senão a empresa oficial de maior porte com esse nome. Abra a página da empresa.

PASSO 2 — Abrir a aba "Sobre": o endereço atual tem formato .../company/SLUG/. Use a ação
`navigate` (go_to_url) para ir a .../company/SLUG/about/ (essa página tem todos os campos).

PASSO 3 — Extrair (ação `extract`, NÃO role manualmente) da aba Sobre:
- nome oficial (cabeçalho)
- Industry / Setor
- Company size / tamanho ("X employees" e a faixa, ex.: "51-200 employees")
- Headquarters / Sede (cidade, UF, país)
- Website / site oficial
- Founded / fundação (ano), se houver
- Specialties / especialidades, se houver

PASSO 4 — Vagas: use `navigate` para .../company/SLUG/jobs/ e diga se há vagas abertas
(sim/não) e, se der pra ver, a política predominante (Remoto/Híbrido/Presencial).

No `done`, responda EXATAMENTE neste formato (uma linha cada; use "-" se não achar):
Nome oficial: <...>
Slug: company/SLUG
Industry: <...>
Company size: <faixa e/ou número, ex.: 51-200 employees>
Headquarters: <cidade, UF, país>
Website: <url>
Founded: <ano>
Specialties: <lista curta>
Contratando: sim|não
Politica remoto: Remoto|Híbrido|Presencial|não-declarado
Se não encontrar a empresa, diga "EMPRESA NAO ENCONTRADA".
"""

FIELDS = {
    "nome_oficial": r"Nome oficial:\s*(.+)",
    "slug_raw":     r"Slug:\s*(.+)",
    "industry_linkedin": r"Industry:\s*(.+)",
    "headcount_linkedin": r"Company size:\s*(.+)",
    "hq_local":     r"Headquarters:\s*(.+)",
    "website":      r"Website:\s*(.+)",
    "founded":      r"Founded:\s*(.+)",
    "specialties":  r"Specialties:\s*(.+)",
    "contratando_raw": r"Contratando:\s*(.+)",
    "politica_remoto": r"Politica remoto:\s*(.+)",
}

def parse(res):
    if not res or "EMPRESA NAO ENCONTRADA" in res.upper():
        return None
    out = {}
    for k, pat in FIELDS.items():
        m = re.search(pat, res, re.IGNORECASE)
        v = (m.group(1).strip() if m else "")
        if v in ("-", "—", "n/a", "N/A", "não-declarado", ""):
            v = None
        out[k] = v
    # slug
    slug = None
    if out.get("slug_raw"):
        ms = re.search(r"company/([A-Za-z0-9\-_%\.]+)", out["slug_raw"])
        slug = ms.group(1).strip("/").lower() if ms else None
    out["slug"] = slug
    out.pop("slug_raw", None)
    # contratando -> bool
    c = (out.pop("contratando_raw", None) or "").lower()
    out["contratando"] = True if c.startswith("s") or "sim" in c else (False if "n" in c else None)
    return out

def task_about(url_slug):
    # já estamos NA aba Sobre da empresa — só extrair (sem busca)
    return f"""
Você JÁ está na aba "Sobre" (About) de uma empresa no LinkedIn ({url_slug}). NÃO use a barra de busca,
NÃO envie mensagens. Use a ação `extract` para ler a página inteira e coletar os campos abaixo.
Se algum não existir, use "-". Depois use `navigate` para a aba de vagas (.../jobs/) e diga se há
vagas abertas.

No `done`, responda EXATAMENTE neste formato:
Nome oficial: <...>
Slug: {url_slug}
Industry: <...>
Company size: <faixa e/ou número, ex.: 51-200 employees>
Headquarters: <cidade, UF, país>
Website: <url>
Founded: <ano>
Specialties: <lista curta>
Contratando: sim|não
Politica remoto: Remoto|Híbrido|Presencial|não-declarado
"""

def _item(nome, url, tarefa, max_steps, pdir, llm, coleta):
    """Um item vigiado: navegador novo, aberto em `url`, lido pelo vigia do início ao fim.

    `llm` é o par `(principal, reserva)` de `monta_llms`: o browser-use troca para a reserva no primeiro erro
    retentável do principal (`fallback_llm`), como em `busca_perfis.py`."""
    principal, reserva = llm

    def cria_agente(browser, deve_parar):
        return Agent(task=tarefa, llm=principal, fallback_llm=reserva, browser=browser, use_vision=False,
                     max_actions_per_step=1, directly_open_url=False,
                     register_should_stop_callback=deve_parar)

    return roda_item_vigiado(nome=nome, abre_browser=lambda: abre_browser(pdir), vigia=coleta.vigia,
                             fio=coleta.fio, url=url, cria_agente=cria_agente, max_steps=max_steps)


def texto_do_item(r):
    """O texto bruto do item, para `parse`; os fins sem leitura viram o texto de erro de sempre."""
    if r.status == "erro":
        return f"(ERRO: {r.erro})"
    final = (r.hist.final_result() if r.hist is not None else None) or None
    if r.status in ("teto", "desvio", "indisponivel"):
        return final or f"(erro: interrompido ({r.status}) {r.sinal or ''})".strip()
    return final or "(sem resultado)"


async def run_url(url, pdir, llm, coleta):
    """Extrai direto de uma company About URL (ex.: .../company/king/about/)."""
    ms = re.search(r"company/([A-Za-z0-9\-_%\.]+)", url)
    slug = ms.group(1).strip("/").lower() if ms else url
    about = f"https://www.linkedin.com/company/{slug}/about/"
    # About = poucos passos; poupa cota do LLM
    r = await _item(slug, about, task_about(f"company/{slug}"), 14, pdir, llm, coleta)
    return slug, r


async def run_one(nome, pdir, llm, coleta):
    r = await _item(nome, search_url(nome), task(nome), 30, pdir, llm, coleta)
    return r


def load(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default

def merge_outputs(nome, parsed):
    hoje = datetime.date.today().isoformat()
    # 1) dados brutos
    data = load(DATA, {})
    data[nome] = {**parsed, "verificado_em": hoje}
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    # 2) urls (vitrine linka URL verificada)
    if parsed.get("slug"):
        urls = load(URLS, {})
        urls[nome] = {"url": f"https://www.linkedin.com/company/{parsed['slug']}/",
                      "slug": parsed["slug"], "confianca": "alta", "via": "browser-use"}
        URLS.write_text(json.dumps(urls, ensure_ascii=False, indent=1), encoding="utf-8")
    # 3) merge aditivo em empresas_porte.json (não sobrescreve estimativa; marca fonte)
    porte = load(PORTE, {})
    rec = porte.get(nome, {"empresa": nome})
    for campo in ("nome_oficial","headcount_linkedin","hq_local","industry_linkedin",
                  "website","founded","specialties","contratando","politica_remoto","slug"):
        if parsed.get(campo) is not None:
            rec[campo] = parsed[campo]
    rec.setdefault("fonte", "linkedin")
    rec["verificado_em"] = hoje
    porte[nome] = rec
    PORTE.write_text(json.dumps(porte, ensure_ascii=False, indent=1), encoding="utf-8")

def _cria_recursos():
    """Só depois de a proteção liberar nascem o perfil do Chrome e os clientes de LLM (principal e reserva)."""
    profiles = Browser.list_chrome_profiles()
    pdir = profiles[0]["directory"] if profiles else None
    return pdir, monta_llms()


def _valor(argv, flag):
    return argv[argv.index(flag) + 1]


async def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    only_all = "--all" in argv
    limit = int(_valor(argv, "--limit")) if "--limit" in argv else None
    url_direta = _valor(argv, "--url") if "--url" in argv else None

    def seleciona():
        if url_direta:
            return [url_direta]
        aliases, done = load(ALIASES, {}), load(DATA, {})
        alvos = [k for k, v in aliases.items() if (only_all or v.get("atual")) and k not in done]
        return alvos[:limit] if limit else alvos

    coleta = inicia_coleta(SCRIPT, Passada.BUSCA, diretorio=ESTADO_COLETA, relogio=lambda: RELOGIO(),
                           seleciona=seleciona, cria_browser=_cria_recursos, empresas=True)
    if coleta.codigo != 0:
        return coleta.codigo
    if coleta.vazio:
        print("Nada a enriquecer: nenhuma empresa pendente.")
        return 0

    with coleta:
        pdir, llm = coleta.recursos
        alvos = coleta.selecionados
        if not url_direta:
            print(f"enriquecendo {len(alvos)} empresas (já feitas: {len(load(DATA, {}))})…")
        achados = {}

        async def faz_item(nome):
            if url_direta:
                slug, r = await run_url(nome, pdir, llm, coleta)
                achados[nome] = (slug, texto_do_item(r), "url")
                return r
            # 1) tenta slug-direto (barato em chamadas Mistral) — override > chute
            slug = SLUG_OVERRIDE.get(nome) or slug_linkedin(nome)
            _, r = await run_url(f"company/{slug}/about/", pdir, llm, coleta)
            res = texto_do_item(r)
            via = f"slug-direto ({slug})"
            if r.efeito.para_rodada or not r.efeito.grava_pessoa:
                return r                          # verificação/login: a conta, não a empresa
            # 2) fallback: fluxo de busca (mais caro) só se o chute falhou E o orçamento comporta
            if is_empty(parse(res)):
                recusa = coleta.recusa_da_proxima()
                if recusa is not None:
                    print(recusa)
                    print(f"  fallback de busca de {nome} não cabe no orçamento: fica pendente.")
                    return ResultadoItem("orcamento", Efeito(para_rodada=True, grava_pessoa=False),
                                         Desfecho.INTERROMPIDA)
                print(f"  slug '{slug}' vazio/errado -> fallback busca")
                await asyncio.sleep(random.uniform(20, 40))   # respira o rate-limit Mistral
                r = await run_one(nome, pdir, llm, coleta)
                res = texto_do_item(r)
                via = "busca"
            achados[nome] = (None, res, via)
            return r

        def aplica(nome, r):
            if not r.efeito.grava_pessoa:
                return
            slug_direto, res, via = achados[nome]
            parsed = parse(res)
            if url_direta:
                print("\n--- RESULTADO BRUTO ---\n" + res + "\n-----------------------")
                if parsed:
                    nome_final = parsed.get("nome_oficial") or slug_direto
                    merge_outputs(nome_final, parsed)
                    print(f"\n✓ {nome_final}: size={parsed.get('headcount_linkedin')} | hq={parsed.get('hq_local')} | "
                          f"industry={parsed.get('industry_linkedin')} | site={parsed.get('website')} | slug={parsed.get('slug')}")
                else:
                    print("✗ não parseável")
                return
            print(res[:400])
            if not is_empty(parsed):
                merge_outputs(nome, parsed)
                print(f"  ✓ [{via}] size={parsed.get('headcount_linkedin')} | hq={parsed.get('hq_local')} | slug={parsed.get('slug')}")
            else:
                d = load(DATA, {})
                d[nome] = {"nao_encontrado": True, "verificado_em": datetime.date.today().isoformat()}
                DATA.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
                print("  ✗ não encontrada")
            sweep_browseruse_temp()   # apaga a cópia de profile (~115MB) que o browser-use deixou

        codigo = await laco_vigiado(alvos, coleta=coleta, faz_item=faz_item, aplica=aplica,
                                    rotulo=str, pacing=PACING)
    print(f"\nfeito. brutos: {DATA}  | merge: {PORTE}  | urls: {URLS}")
    return codigo


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
