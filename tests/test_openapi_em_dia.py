"""O OpenAPI versionado acompanha a API (C44).

Os tipos TypeScript dos apps são gerados de `shared/api/openapi.json`. Se um
schema muda no backend e o arquivo não é reexportado, os apps seguem
compilando contra o formato antigo, que é o defeito que o C44 fecha. O
elo seguinte (os tipos atrás do arquivo) é o passo "tipos da API em dia" do CI.
"""

import json

from app.main import app
from scripts.exportar_openapi import DESTINO


def test_openapi_versionado_e_o_da_api():
    assert DESTINO.exists(), "rode: python scripts/exportar_openapi.py"
    versionado = json.loads(DESTINO.read_text(encoding="utf-8"))
    assert versionado == app.openapi(), (
        "A API mudou e shared/api/openapi.json não. Rode "
        "`python scripts/exportar_openapi.py` e `npm run gerar-tipos` no frontend-app."
    )
