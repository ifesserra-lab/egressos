"""
(b) Refina setor_real via LLM usando industry_linkedin + specialties (dado PÚBLICO de empresa). PRESERVA todos os
campos de empresas_porte.json (não sobrescreve como a versão antiga de mistral_porte.py). Nenhum nome de egresso é
enviado — só nome/industry/specialties da empresa.

RESERVA: a Mistral primeiro; o lote em que ela falha vai a um Claude barato (`llm_texto.py`, o mesmo padrão de
`sugere_areas_mistral.py`). `setor_fonte` diz quem classificou: "mistral" ou "anthropic". Setor fora da taxonomia,
ou empresa que não foi pedida, é descartado.

Uso:  uv run python pipeline/classify_mistral.py            # só os que estão 'Outros'/sem setor_real
      uv run python pipeline/classify_mistral.py --all      # reclassifica todos os enriquecidos
"""
from __future__ import annotations

import json
import sys
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))      # `llm_texto` mora ao lado

import llm_texto  # noqa: E402
from egressos_core import dados  # noqa: E402

TAXO = ["Fintech / Banco", "Games", "Saúde / Bio", "E-commerce / Varejo",
        "Consultoria / Serviços TI", "Dados / IA", "Segurança / Cyber",
        "Telecom / Redes", "Educação", "Governo / Defesa",
        "Indústria / Energia / Logística", "Software / Produto",
        "Mídia / Publicidade", "Esportes / Apostas", "Logística / Mobilidade", "Outros"]

SYS = ("Você classifica o SETOR de empresas (empregadores de egressos de TI). "
       "Use EXATAMENTE um rótulo desta lista para cada empresa: " + " | ".join(TAXO) + ". "
       "Baseie-se no nome + industry + specialties fornecidos (dado público do LinkedIn). "
       "Ex.: Armed Forces->Governo / Defesa; Hospital/Health->Saúde / Bio; Spectator Sports/betting->Esportes / Apostas; "
       "Advertising->Mídia / Publicidade; Banking/Payments/Insurance->Fintech / Banco; Retail/Wholesale->E-commerce / Varejo. "
       'Responda SOMENTE JSON: {"empresas":[{"empresa":"<nome>","setor":"<rótulo da lista>"}]}')

LOTE = 25


def main(argv: Sequence[str] | None = None, *, chamar: llm_texto.Chamar | None = None,
         chamar_reserva: llm_texto.Chamar | None = None, espera: float = 1) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    todos = "--all" in argv
    provedores = llm_texto.provedores(dados.ROOT, chamar=chamar, chamar_reserva=chamar_reserva)
    if not provedores:
        print(llm_texto.SEM_PROVEDOR)
        return 2
    arquivo = dados.caminho("empresas_porte")
    porte = json.loads(arquivo.read_text(encoding="utf-8"))
    alvos = []
    for k, v in porte.items():
        if not (v.get("industry_linkedin") or v.get("specialties")):
            continue                                  # sem dado verificado -> pula
        if todos or v.get("setor_real") in (None, "Outros"):
            alvos.append(k)
    if not alvos:
        print("nada a refinar.")
        return 0
    print(f"refinando setor de {len(alvos)} empresas ({', '.join(p.rotulo for p in provedores)})…")
    linhas = []
    for k in alvos:
        v = porte[k]
        linhas.append(f'- {k} | industry: {v.get("industry_linkedin") or "-"} | '
                      f'specialties: {(v.get("specialties") or "-")[:180]}')
    got: dict[str, tuple[str, str]] = {}              # empresa -> (setor, quem classificou)
    for i in range(0, len(linhas), LOTE):
        pedidas = set(alvos[i:i + LOTE])
        achado = llm_texto.responde_json(SYS, "Empresas:\n" + "\n".join(linhas[i:i + LOTE]), provedores,
                                         rotulo_do_lote=f"lote {i // LOTE + 1}")
        if achado is not None:
            resposta, prov = achado
            for o in resposta.get("empresas", []) if isinstance(resposta, dict) else []:
                if isinstance(o, dict) and o.get("empresa") in pedidas and o.get("setor") in TAXO:
                    got[o["empresa"]] = (o["setor"], prov.rotulo)
        time.sleep(espera)
    for k, (setor, fonte) in got.items():
        porte[k]["setor_real"] = setor
        porte[k]["setor_fonte"] = fonte
    arquivo.write_text(json.dumps(porte, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"refinadas {len(got)}/{len(alvos)}.\n")
    c = Counter(v.get("setor_real") for v in porte.values() if v.get("setor_real"))
    print("== SETOR REAL ==")
    for s, m in c.most_common():
        print(f"  {m:2}  {s}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
