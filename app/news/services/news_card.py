"""
O card do Radar 360: o que o redator preenche e o que o sistema confere.

O card não é imagem feita por IA. É um modelo fixo, desenhado no app, que o
redator preenche com campos tirados do abstract. Por isso o desenho sempre bate
com o número, e por isso cada número é conferido aqui antes de ir ao ar.

FIGURAS
- `proporcao`: quantos em cada cem, num grupo só (ex.: 85% responderam). Anel.
- `reducao_relativa`: redução relativa de HR, RR ou razão de taxas
  (HR 0,70 = 30%). Anel cortado. NUNCA para odds ratio.
- `dois_grupos`: o mesmo desfecho em dois grupos (14% contra 20%). Dois anéis.
- `melhora_piora`: setas, quando o resultado não cabe num número.
- `so_frase`: revisão, diretriz, humor ou estudo sem número claro.

FORMATO GUARDADO (`Article.card`)
    {"figura": ..., "frase": [antes, destaque, depois], "titulo_curto": ...,
     "achado": ..., "pontos": [{"rotulo": ..., "texto": ...}],
     # proporcao / reducao_relativa:
     "valor": 85, "valor_texto": "85%", "legenda": "responderam na LLC",
     # dois_grupos:
     "medida": "morreram em 90 dias",
     "grupos": [{"nome": ..., "valor": 14, "valor_texto": "14%"}, {...}],
     # melhora_piora:
     "itens": [{"direcao": "aumentou"|"diminuiu"|"sem_diferenca", "texto": ..., "alerta": bool}],
     # so_frase: "legenda"}

Figura que não passa na conferência vira `so_frase` (o texto já foi revisado;
o desenho é que não tinha como bater com o abstract). Sem os textos básicos, não
há card: o app mostra o título.
"""

import json
import logging
import re

from app.news.services.news_llm import _numeros, texto_puro

logger = logging.getLogger(__name__)

FIGURAS = ["proporcao", "reducao_relativa", "dois_grupos", "melhora_piora", "so_frase"]
ROTULOS = ["Resultado", "Em quem", "Ressalva", "Pergunta", "Do que trata"]
DIRECOES = ["aumentou", "diminuiu", "sem_diferenca"]

# O design cabe a frase em três linhas do card. Folga de 5 sobre os 85 do design.
MAX_FRASE = 90
MAX_TITULO_CURTO = 48
MAX_ACHADO = 56

SCHEMA = {
    "type": "object",
    "description": "Campos do card do app. Siga as regras do card no sistema.",
    "properties": {
        "figura": {"type": "string", "enum": FIGURAS},
        "frase_antes": {"type": "string", "description": "Texto antes do destaque (pode ser vazio)"},
        "frase_destaque": {"type": "string", "description": "A parte em destaque: em geral a intervenção"},
        "frase_depois": {"type": "string", "description": "Texto depois do destaque (pode ser vazio)"},
        "titulo_curto": {"type": "string", "description": "Até 45 caracteres"},
        "achado_curto": {"type": "string", "description": "O resultado em até 50 caracteres"},
        "pontos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "rotulo": {"type": "string", "enum": ROTULOS},
                    "texto": {"type": "string"},
                },
                "required": ["rotulo", "texto"],
            },
        },
        "valor": {"type": "number", "description": "proporcao ou reducao_relativa: de 0 a 100"},
        "valor_texto": {"type": "string", "description": "Como o número aparece: \"85%\", \"−30%\""},
        "legenda": {"type": "string", "description": "O que o número mede, em minúsculas"},
        "medida": {"type": "string", "description": "dois_grupos: o desfecho medido nos dois"},
        "grupo_a_nome": {"type": "string"},
        "grupo_a_valor": {"type": "number"},
        "grupo_b_nome": {"type": "string"},
        "grupo_b_valor": {"type": "number"},
        "itens": {
            "type": "array",
            "description": "melhora_piora: de 1 a 3 linhas",
            "items": {
                "type": "object",
                "properties": {
                    "direcao": {"type": "string", "enum": DIRECOES},
                    "texto": {"type": "string"},
                    "alerta": {"type": "boolean", "description": "true quando é um dano (ex.: mais sangramento)"},
                },
                "required": ["direcao", "texto"],
            },
        },
    },
    "required": ["figura", "frase_destaque", "titulo_curto", "achado_curto", "pontos"],
}

REGRAS = """\
Regras do card (campo `card`), um resumo visual da notícia no app:
- figura: escolha UMA.
  - "dois_grupos": o mesmo desfecho em dois grupos, com o PERCENTUAL de cada um no abstract \
(ex.: morreram 14% sem antiviral e 20% com oseltamivir). Preencha medida, grupo_a_* e grupo_b_*. \
Média, horas, dias, pontos de escala ou eventos por paciente-ano NÃO são percentual: use \
melhora_piora ou so_frase.
  - "reducao_relativa": o abstract traz hazard ratio, risco relativo ou razão de taxas (rate \
ratio, IRR). valor = (1 − medida) × 100, arredondado (HR 0,70 = 30); valor_texto "−30%"; \
legenda "no risco relativo de <desfecho>". NUNCA use com odds ratio: odds ratio não é risco.
  - "proporcao": um percentual de um grupo só, que está no abstract (ex.: 85% responderam). \
valor, valor_texto e legenda.
  - "melhora_piora": o resultado não cabe num número (ex.: sem diferença em morte, mais \
sangramento). itens com direcao, texto curto e alerta=true quando é dano.
  - "so_frase": revisão, diretriz, método, humor ou estudo sem número claro. legenda curta.
  Na dúvida entre um número e só a frase, prefira a frase.
- frase_antes + frase_destaque + frase_depois: uma frase de NO MÁXIMO 80 caracteres no total \
sobre o que foi estudado, sem verbo de resultado. frase_destaque é a intervenção ou o tema, pelo \
nome genérico, nunca a marca. Ex.: "" + "Oseltamivir" + " na influenza grave com suporte orgânico".
- titulo_curto: até 40 caracteres (ex.: "Oseltamivir na influenza grave").
- achado_curto: o resultado em até 45 caracteres, com o número quando houver \
(ex.: "Mortes: 20%, contra 14% sem antiviral").
- grupo_a_nome e grupo_b_nome: até 20 caracteres, em minúsculas, salvo nome próprio \
(ex.: "sem antiviral", "oseltamivir"). Se houver mais de dois grupos, escolha os dois que \
resumem o achado e diga o resto nos pontos.
- pontos: frases curtas e completas, de até 140 caracteres cada. "Resultado" (os números \
principais), "Em quem" (a população, com o número de participantes) e "Ressalva" (uma \
limitação que decorre do desenho ou que o abstract aponta), só se houver uma. "Pergunta" ou \
"Do que trata" SÓ quando o estudo não tem resultado numérico (revisão, método, protocolo).
- Escreva "contra", nunca "vs.". Sem siglas que o médico não reconheça.
- Todo número do card precisa estar no abstract, menos o valor da reducao_relativa, que é a conta acima.
"""


def _limpo(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _no_abstract(numero, abstract_nums: set[str]) -> bool:
    return any(n in abstract_nums for n in _numeros(str(numero)))


_PERCENTUAL = re.compile(r"(\d+(?:[.,·]\d+)?)\s?(?:%|percent\b|por cento\b)", re.I)


def _percentuais(abstract: str) -> set[str]:
    """Os números que o abstract escreve COMO PERCENTUAL. O anel desenha "quantos
    em cada cem": 41,1 horas de sol no mês não é 41,1%, ainda que o número esteja
    no abstract."""
    return {n for m in _PERCENTUAL.findall(texto_puro(abstract)) for n in _numeros(m)}


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if 0 <= f <= 100 else None


def _fmt(v: float) -> str:
    return (f"{v:.1f}".rstrip("0").rstrip(".")).replace(".", ",")


_MEDIDA_DE_RISCO = re.compile(
    r"hazard ratio|risk ratio|relative risk|rate ratio|incidence rate ratio|\bHR\b|\bRR\b|\bIRR\b|razão de risco|risco relativo",
    re.I,
)
_ODDS = re.compile(r"odds ratio|\bOR\b|razão de chances", re.I)


def _reducao_confere(valor: float, abstract: str, abstract_nums: set[str]) -> bool:
    """A redução relativa precisa vir de HR/RR/razão de taxas do abstract: ou o
    percentual está lá, ou 1 − valor/100 bate com uma medida dele."""
    if not _MEDIDA_DE_RISCO.search(abstract):
        return False
    if _fmt(valor).replace(",", ".") in abstract_nums:
        return True
    alvo = round(1 - valor / 100, 2)
    for n in abstract_nums:
        try:
            if abs(float(n) - alvo) <= 0.011:
                return True
        except ValueError:
            continue
    return False


def montar(entrada: dict | None, abstract: str) -> tuple[dict | None, list[str]]:
    """Valida o que o modelo preencheu e devolve (card, avisos).

    `avisos` explica o que foi rebaixado ou descartado, para o log.
    """
    # Em ~1 de cada 4 chamadas do preenchimento do acervo o modelo embrulha
    # tudo numa chave `card` ({"card": {...}}) em vez de mandar os campos na
    # raiz da ferramenta. O conteúdo vem certo, só no lugar errado: sem isto,
    # 89 de 346 posts ficaram sem card no backfill de 23/12.
    if isinstance(entrada, dict) and set(entrada) == {"card"}:
        entrada = entrada["card"]
        if isinstance(entrada, str):
            try:
                entrada = json.loads(entrada)
            except ValueError:
                entrada = None
    if not isinstance(entrada, dict):
        return None, ["sem card na resposta"]
    avisos: list[str] = []
    frase = [_limpo(entrada.get("frase_antes")), _limpo(entrada.get("frase_destaque")), _limpo(entrada.get("frase_depois"))]
    # Espaço entre as partes: o modelo às vezes não põe, e o app junta as três.
    if frase[0] and not frase[0].endswith(" "):
        frase[0] += " "
    if frase[2] and frase[2][0] not in ",.;:?!":
        frase[2] = " " + frase[2]
    titulo, achado = _limpo(entrada.get("titulo_curto")), _limpo(entrada.get("achado_curto"))
    brutos = entrada.get("pontos") or []
    if isinstance(brutos, str):
        # O modelo às vezes manda a lista serializada como texto.
        try:
            brutos = json.loads(brutos)
        except ValueError:
            brutos = []
    pontos = [
        {"rotulo": p["rotulo"], "texto": _limpo(p.get("texto"))}
        for p in (brutos if isinstance(brutos, list) else [])
        if isinstance(p, dict) and p.get("rotulo") in ROTULOS and _limpo(p.get("texto"))
    ]
    # A frase sem trecho em destaque ainda é frase: o app só não pinta nada.
    faltando = [nome for nome, v in (("frase", "".join(frase).strip()), ("título curto", titulo),
                                     ("achado", achado), ("pontos", pontos)) if not v]
    if faltando:
        return None, [f"card sem {', '.join(faltando)}"]
    if len("".join(frase)) > MAX_FRASE:
        avisos.append(f"frase com {len(''.join(frase))} caracteres")
    if len(titulo) > MAX_TITULO_CURTO or len(achado) > MAX_ACHADO:
        avisos.append("título curto ou achado longo demais")

    card = {"frase": frase, "titulo_curto": titulo, "achado": achado, "pontos": pontos}
    nums = set(_numeros(abstract))
    pcts = _percentuais(abstract)
    figura = entrada.get("figura")
    legenda = _limpo(entrada.get("legenda"))

    if figura in ("proporcao", "reducao_relativa"):
        valor = _num(entrada.get("valor"))
        texto = _limpo(entrada.get("valor_texto"))
        if valor is None or not texto or not legenda:
            avisos.append(f"{figura} sem valor ou legenda")
        elif figura == "proporcao" and not _no_abstract(valor, pcts):
            avisos.append(f"proporção {valor} não está no abstract como percentual")
        elif figura == "reducao_relativa" and not _reducao_confere(valor, abstract, nums):
            avisos.append(
                "redução relativa sem HR/RR/razão de taxas que a sustente"
                + (" (o abstract traz odds ratio)" if _ODDS.search(abstract) else "")
            )
        else:
            card.update(figura=figura, valor=valor, valor_texto=texto, legenda=legenda)
            return card, avisos

    elif figura == "dois_grupos":
        a, b = _num(entrada.get("grupo_a_valor")), _num(entrada.get("grupo_b_valor"))
        na, nb = _limpo(entrada.get("grupo_a_nome")), _limpo(entrada.get("grupo_b_nome"))
        medida = _limpo(entrada.get("medida"))
        if a is None or b is None or not (na and nb and medida):
            avisos.append("dois_grupos incompleto")
        elif not (_no_abstract(a, pcts) and _no_abstract(b, pcts)):
            avisos.append(f"dois_grupos com número que não é percentual do abstract ({a}, {b})")
        else:
            card.update(
                figura=figura, medida=medida,
                grupos=[
                    {"nome": na, "valor": a, "valor_texto": f"{_fmt(a)}%"},
                    {"nome": nb, "valor": b, "valor_texto": f"{_fmt(b)}%"},
                ],
            )
            return card, avisos

    elif figura == "melhora_piora":
        itens = [
            {"direcao": i["direcao"], "texto": _limpo(i.get("texto")), "alerta": bool(i.get("alerta"))}
            for i in (entrada.get("itens") or [])
            if isinstance(i, dict) and i.get("direcao") in DIRECOES and _limpo(i.get("texto"))
        ][:3]
        if itens:
            card.update(figura=figura, itens=itens)
            return card, avisos
        avisos.append("melhora_piora sem itens")

    elif figura != "so_frase":
        avisos.append(f"figura desconhecida: {figura!r}")

    # Rebaixa para só a frase: o texto já passou pela revisão; o desenho não.
    card.update(figura="so_frase", legenda=legenda or achado)
    return card, avisos


def para_revisao(card: dict | None) -> str:
    """O card em texto, para o revisor conferir junto com o post."""
    if not card:
        return ""
    linhas = [
        f"Frase: {''.join(card['frase'])}",
        f"Título curto: {card['titulo_curto']}",
        f"Achado: {card['achado']}",
    ]
    fig = card["figura"]
    if fig in ("proporcao", "reducao_relativa"):
        linhas.append(f"Desenho ({fig}): {card['valor_texto']} {card['legenda']}")
    elif fig == "dois_grupos":
        g = card["grupos"]
        linhas.append(f"Desenho (dois grupos): {card['medida']}: {g[0]['valor_texto']} ({g[0]['nome']}) e {g[1]['valor_texto']} ({g[1]['nome']})")
    elif fig == "melhora_piora":
        linhas += [f"Desenho (seta {i['direcao']}): {i['texto']}" for i in card["itens"]]
    else:
        linhas.append(f"Legenda: {card.get('legenda', '')}")
    linhas += [f"{p['rotulo']}: {p['texto']}" for p in card["pontos"]]
    return "\n".join(linhas)
