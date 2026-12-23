"""
Registro de todo gasto com modelo, uma linha por chamada (C28 do plano-correcoes-2).

Pela Q4, o painel mostra o gasto inteiro com IA, como na fatura. Até o C28 só a
resposta final tinha custo (`interactions.token_cost_usd`). Agora toda chamada
que custa passa por aqui:

  - `registrar(db, ...)`: quem tem a sessão da requisição (orquestrador,
    uploads, extração de calculadora, redator). A linha entra na
    mesma transação da resposta.
  - `registrar_avulso(...)`: quem não recebe o banco (`chamar_json`, o cache
    semântico, a limpeza de bula). Abre sessão própria e NUNCA levanta: o
    registro é contabilidade, e falhar nele não pode tirar a resposta do
    médico.

Isto não mexe no medidor semanal (`usage_service.record_cost`): o teto do
beta continua sobre o custo da resposta, como antes.

`tests/test_custo_ia.py` varre o fonte: arquivo que chama modelo registra, e
ninguém chama `calculate_cost` por fora daqui.
"""

import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.models.models import CustoIA
from app.services.pricing import calculate_cost

logger = logging.getLogger(__name__)

# Origens de quem registra com a sessão da requisição. As de `chamar_json` são
# o `nome` de cada chamada (triagem, clarificacao, especialidade, citacoes,
# extracao_medicamentos, tagger...).
RESPOSTA = "resposta"
# "resposta_agregador" existe em linhas antigas de `custos_ia`: o agregador
# saiu na Q5 (2026-12-22) e ninguém grava mais essa origem.
DESCRICAO_IMAGEM = "descricao_imagem"
EXTRACAO_CALCULADORA = "extracao_calculadora"
REDATOR_NOTICIAS = "redator_noticias"
REVISOR_NOTICIAS = "revisor_noticias"
CACHE_SEMANTICO = "cache_semantico"
LIMPEZA_BULA = "limpeza_bula"

# Trocada nos testes (`tests/conftest.py` desliga por padrão).
_fabrica = async_session_factory


async def registrar(
    db: AsyncSession,
    *,
    origem: str,
    modelo: str,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    cache_leitura: int | None = None,
    cache_escrita: int | None = None,
    adicional_usd: Decimal = Decimal("0"),
    user_id: UUID | None = None,
) -> Decimal:
    """Calcula o custo, põe a linha na sessão (sem commit) e devolve o custo.

    `adicional_usd`: o que não é token: busca web, ferramentas da Maritaca.
    Sem consumo nenhum (chamada que falhou antes de gastar), não grava linha.
    """
    if not (tokens_in or tokens_out or cache_leitura or cache_escrita or adicional_usd):
        return Decimal("0")
    custo = await calculate_cost(
        db, modelo, tokens_in, tokens_out,
        cache_leitura=cache_leitura, cache_escrita=cache_escrita,
    ) + Decimal(str(adicional_usd))
    db.add(CustoIA(
        origem=origem,
        modelo=modelo,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cache_leitura=cache_leitura,
        cache_escrita=cache_escrita,
        custo_usd=custo,
        user_id=user_id,
    ))
    return custo


async def registrar_avulso(**kwargs) -> None:
    """`registrar` numa sessão própria, para quem não recebe o banco. Nunca levanta."""
    if _fabrica is None:
        return
    try:
        async with _fabrica() as db:
            await registrar(db, **kwargs)
            await db.commit()
    except Exception as e:
        logger.warning(
            "Custo de IA não registrado (%s, %s): %s: %s",
            kwargs.get("origem"), kwargs.get("modelo"), type(e).__name__, e,
        )
