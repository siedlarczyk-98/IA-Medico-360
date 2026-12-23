import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import async_session_factory, get_db
from app.core.limiter import limiter
from app.core.sse import com_heartbeat
from app.models.models import User
from app.news.services.news_conversa import contexto_da_noticia
from app.services.file_extractor_service import resolve_files_context
from app.services.orquestrador_modes import OrquestradorMode
from app.services.orquestrador_stream_service import OrquestradorStreamService
from app.services.usage_service import check_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/orquestrador", tags=["Orquestrador Multi-Agente"])

# Instrução usada quando o médico envia só o anexo, sem digitar nada. O front
# permite (o botão de enviar habilita com texto OU anexo), mas o `prompt` era
# obrigatório com `min_length=1`: a mensagem morria em 422 antes de chegar à
# rota, sem nada no log além do status. Parecia bug do arquivo — o mesmo
# arquivo funcionava para quem digitava uma pergunta junto.
PROMPT_SO_ANEXO = "Analise o conteúdo do(s) arquivo(s) anexado(s)."


class OrquestradorRequest(BaseModel):
    prompt: str = Field(
        default="",
        max_length=4000,
        description="Pergunta do médico. Pode vir vazia só quando há anexo.",
    )
    conversation_id: UUID | None = Field(
        default=None,
        description="ID da conversa existente (ou None para criar nova)",
    )
    force: bool = Field(
        default=False,
        description="Se true, pula a etapa de clarificação e executa o pipeline completo diretamente.",
    )
    clarification_answers: str | None = Field(
        default=None,
        description="Respostas do médico às perguntas de clarificação. Quando presente, o backend busca o prompt original e monta o contexto completo.",
    )
    effort: str = Field(
        default="detalhado",
        description="Nível de esforço da resposta: 'rápido' (conciso) ou 'detalhado' (padrão).",
    )
    mode: str | None = Field(
        default=None,
        description="Modo explícito (QUICK_SEARCH, CLINICAL_REASONING, PHARMA_CHECK, PHARMA_BULA, PHARMA_RECEITA, PHARMA_GENERICO, PRODUCTIVITY, EXAM_REVIEW, DATA_OCEAN, NOTICIA). Se informado, pula a triagem automática. DATA_OCEAN e NOTICIA só chegam por aqui: a triagem nunca os escolhe. NOTICIA exige `noticia_id`.",
    )
    noticia_id: int | None = Field(
        default=None,
        description=(
            "Conversa sobre um estudo do Radar 360 (botão Kortex da notícia). Força o modo "
            "NOTICIA e põe o abstract e o texto do Radar no contexto do modelo. Mande em TODA "
            "mensagem da conversa: o histórico guarda só as perguntas e as respostas."
        ),
    )
    folder_id: UUID | None = Field(
        default=None,
        description="Pasta onde a nova conversa será criada (opcional).",
    )
    file_id: UUID | None = Field(
        default=None,
        description=(
            "DEPRECADO — use `file_ids`. Mantido porque clientes antigos ainda "
            "enviam este campo; é tratado como uma lista de um elemento."
        ),
    )
    file_ids: list[UUID] = Field(
        default_factory=list,
        description=(
            "IDs de extrações enviadas via /uploads/extract. Até 5 por mensagem — "
            "cada imagem custa uma chamada de visão e pesa base64 no prompt."
        ),
    )

    @model_validator(mode="after")
    def _prompt_ou_anexo(self) -> "OrquestradorRequest":
        if not self.prompt.strip():
            if not self.anexos():
                raise ValueError("Envie uma pergunta ou um arquivo.")
            self.prompt = PROMPT_SO_ANEXO
        # Sem o id o modo discutiria "o estudo" sem estudo nenhum no contexto.
        if self.mode == OrquestradorMode.NOTICIA and self.noticia_id is None:
            raise ValueError("O modo NOTICIA precisa do `noticia_id`.")
        # A notícia decide o modo: o botão é a única porta de entrada dele.
        if self.noticia_id is not None:
            self.mode = OrquestradorMode.NOTICIA.value
        return self

    def anexos(self) -> list[UUID]:
        """Anexos da mensagem, unificando o campo novo e o legado sem duplicar."""
        ids = list(self.file_ids)
        if self.file_id and self.file_id not in ids:
            ids.insert(0, self.file_id)
        return ids


@router.post("/stream")
@limiter.limit("30/minute")
async def orquestrador_stream(
    request: Request,
    body: OrquestradorRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Orquestrador Multi-Agente com streaming SSE (Server-Sent Events).
    Retorna tokens em tempo real conforme o modelo gera a resposta.

    Eventos SSE:
    - start      → modo e confiança da triagem
    - cache_hit  → resposta completa cacheada (encerra stream)
    - token      → fragmento de texto do modelo
    - text_done  → texto completo; o cliente já pode liberar a digitação
    - done       → metadados finais (PubMed, custo, specialty, etc.)
    - error      → erro fatal

    Modos (triagem automática, ou o escolhido pelo médico):
    - QUICK_SEARCH → Perplexity (respostas rápidas com fontes)
    - CLINICAL_REASONING → Claude Sonnet (raciocínio clínico avançado)
    - PHARMA_CHECK → PharmaDB (interações medicamentosas entre 2+ fármacos)
    - PHARMA_BULA → PharmaDB (bula completa de um medicamento)
    - PHARMA_RECEITA → PharmaDB (receituário e dispensação — Portaria 344)
    - PHARMA_GENERICO → PharmaDB (genéricos e similares intercambiáveis)
    - PRODUCTIVITY → GPT-5.4 Nano (tarefas não clínicas)
    - NOTICIA → Claude Sonnet (conversa sobre um estudo do Radar 360). Só com
      `noticia_id`; o estudo entra no contexto de cada mensagem.
    - DATA_OCEAN → Sabiá 4 Thinking (bases públicas brasileiras). Só por escolha
      explícita do médico; o fluxo agêntico roda inteiro na Maritaca antes do texto.

    Os modos de farmácia são atendidos por `orquestrador_pharma`: a base responde
    de uma vez, então o texto chega num único evento `token`. É o único caminho
    do orquestrador desde que o `/query` foi aposentado (C32).
    """
    await check_limit(db, user)
    # Antes dos anexos e do commit: notícia inexistente é 404, não um stream que
    # começa e falha.
    contexto = await contexto_da_noticia(db, body.noticia_id) if body.noticia_id is not None else None
    prompt, images, extractions = await resolve_files_context(body.prompt, body.anexos(), user.id, db)
    attachment_ids = [e.id for e in extractions]

    # DEVOLVE A CONEXÃO AGORA. O FastAPI só encerra a dependência `get_db` depois
    # de enviar o corpo — e o corpo aqui é um stream de 13 a 57 segundos. Sem este
    # commit a sessão da requisição ficava ociosa DENTRO de uma transação por
    # toda a resposta, segurando uma conexão do pool sem fazer nada. Somada à do
    # serviço de stream eram DUAS por resposta: cerca de 20 respostas simultâneas
    # esgotavam o pool (30+10), e a partir daí toda requisição autenticada
    # esperava 30 s e falhava. Depois do commit a sessão continua válida, só não
    # segura conexão; o `get_db` a fecha no fim como sempre.
    await db.commit()

    service = OrquestradorStreamService(
        session_factory=async_session_factory,
        user_id=user.id,
        company_id=user.company_id,
        user_specialty=user.specialty,
        user_med_status=user.med_status,
    )
    return StreamingResponse(
        # `com_heartbeat`: `: ping` a cada 15 s de silêncio, para proxy e
        # balanceador não cortarem o stream enquanto o modelo pensa.
        com_heartbeat(service.stream(
            prompt=prompt,
            conversation_id=body.conversation_id,
            force=body.force,
            clarification_answers=body.clarification_answers,
            effort=body.effort,
            mode=body.mode,
            folder_id=body.folder_id,
            image_content=images,
            attachment_ids=attachment_ids,
            contexto=contexto,
            noticia_id=body.noticia_id,
        )),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Content-Encoding": "identity",  # prevent GZipMiddleware from buffering SSE chunks
        },
    )