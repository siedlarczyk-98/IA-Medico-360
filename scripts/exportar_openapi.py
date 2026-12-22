"""Exporta o OpenAPI da API para `shared/api/openapi.json` (C44).

Os tipos TypeScript dos apps saem desse arquivo (`npm run gerar-tipos` no
frontend-app), em vez de cada app reescrever à mão o formato das respostas.
Foi assim que o `UserResponse` chegou a duas versões divergentes entre si e
do backend.

Rodar depois de mudar qualquer schema de request ou response:

    python scripts/exportar_openapi.py
    cd frontend-app && npm run gerar-tipos

`tests/test_openapi_em_dia.py` reprova quando o arquivo está atrás da API, e o
passo "tipos da API em dia" do job frontend-app no CI quando os tipos estão
atrás do arquivo. Não abre conexão com banco nem Redis: só importa o app.
"""

import json
import os
import secrets
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DESTINO = RAIZ / "shared" / "api" / "openapi.json"


def esquema_atual() -> dict:
    # O Settings exige estas variáveis para importar o app; nenhum valor aqui
    # muda o esquema (não há rota condicionada ao ambiente).
    os.environ.setdefault("APP_ENV", "development")
    os.environ.setdefault("JWT_SECRET_KEY", secrets.token_hex(32))
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x:x@localhost:1/x")
    sys.path.insert(0, str(RAIZ))
    from app.main import app

    return app.openapi()


def serializar(esquema: dict) -> str:
    return json.dumps(esquema, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    DESTINO.parent.mkdir(parents=True, exist_ok=True)
    DESTINO.write_text(serializar(esquema_atual()), encoding="utf-8", newline="\n")
    print(f"OpenAPI exportado: {DESTINO.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
