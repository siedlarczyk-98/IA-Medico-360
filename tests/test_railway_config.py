"""A configuração do Railway versionada (C46) protege o deploy e não vaza segredo.

`.railway/railway.ts` saiu de `railway config pull` e descreve o projeto
inteiro. Duas regras que um teste consegue cobrar sem falar com o Railway:

- Todo serviço que sai deste repositório espera a CI (`checkSuites: true`).
  Sem isso, a main ficou dias com a CI vermelha e cada merge subiu assim
  mesmo.
- Nenhuma variável vai com valor no arquivo: só `preserve()` (o valor fica no
  Railway). `railway config pull --include-variables` escreveria as chaves de
  API em texto puro, e o arquivo é commitado.
"""

import re
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parents[1] / ".railway" / "railway.ts"
TEXTO = ARQUIVO.read_text(encoding="utf-8")


def test_toda_fonte_do_github_espera_a_ci():
    fontes = re.findall(r"github\(\s*\"[^\"]+\"\s*,\s*\{([^}]*)\}", TEXTO)
    assert fontes, "nenhuma fonte github() encontrada em .railway/railway.ts"
    for opcoes in fontes:
        assert re.search(r"checkSuites:\s*true", opcoes), (
            f"fonte do GitHub sem esperar a CI: github(..., {{{opcoes}}})"
        )
    assert "github(" in TEXTO and TEXTO.count("github(") == len(fontes)


def test_nenhuma_variavel_vai_com_valor():
    blocos = re.findall(r"\benv:\s*\{([^}]*)\}", TEXTO)
    assert blocos, "nenhum bloco env encontrado"
    for bloco in blocos:
        for chave, valor in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([^,]+)", bloco):
            assert valor.strip() == "preserve()", (
                f"{chave} está com valor no arquivo; use preserve() e deixe o valor no Railway"
            )
