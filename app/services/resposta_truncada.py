"""
Aviso de resposta cortada pelo limite de tokens (C21 do plano-correcoes-2).

O provider marca `truncado` (ver `ProviderResponse.truncado`). Quem mostra a
resposta ao médico chama `com_aviso` e grava `truncada` no `extra_metadata` da
`InteractionResponse`. Chamadas internas (triagem, extração de JSON) não usam
isto: o aviso no meio de um JSON quebraria a leitura.

O aviso vai DENTRO do texto, e não num evento à parte: assim ele aparece na
tela sem mudança no frontend, fica no histórico ao reabrir a conversa e sai
junto se o médico copiar a resposta.
"""

import logging

logger = logging.getLogger(__name__)

AVISO = (
    "\n\n---\n"
    "*Resposta interrompida: ela chegou ao limite de tamanho e pode estar "
    "incompleta. Peça para continuar ou faça uma pergunta mais específica.*"
)


def com_aviso(texto: str, truncada: bool, *, modelo: str | None, onde: str) -> str:
    """`texto` com o aviso no fim, se a resposta foi cortada. Loga o corte."""
    if not truncada:
        return texto
    logger.warning("Resposta cortada pelo limite de tokens: modelo=%s onde=%s", modelo, onde)
    return texto + AVISO
