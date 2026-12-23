from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.limiter import limiter
from app.models.models import Conversation, FileExtraction, Folder, Interaction, User
from app.schemas.conversations import (
    AttachmentOut,
    ConversationDetail,
    ConversationMessage,
    ConversationRename,
    ConversationSummary,
)
from app.services.context_budget import separar_anexo
from app.services.response_metadata import read_response_metadata

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _texto_da_bolha(prompt_text: str, anexos: list | None) -> str:
    """O que o médico escreveu, sem o texto do anexo que o prompt carrega.

    A mensagem salva é o prompt montado, com o conteúdo do arquivo dentro. Com
    o anexo vindo como cartão (`attachments`), repeti-lo na bolha mostrava o PDF
    inteiro e, no formato do C39, as etiquetas. Sem vínculo de anexo (mensagens
    anteriores à migration 001), o texto embutido é o único registro do arquivo
    e fica como está.
    """
    if not anexos:
        return prompt_text
    _, pergunta = separar_anexo(prompt_text)
    return pergunta


@router.get("", response_model=list[ConversationSummary])
@limiter.limit("60/minute")
async def list_conversations(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
):
    result = await db.execute(
        select(Conversation)
        .where(Conversation.user_id == current_user.id, Conversation.status.is_(True))
        .order_by(Conversation.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return result.scalars().all()


@router.patch("/{conversation_id}", response_model=ConversationSummary)
@limiter.limit("30/minute")
async def rename_conversation(
    request: Request,
    conversation_id: UUID,
    body: ConversationRename,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Renomeia a conversa. Só o dono, e só conversa ativa — como a leitura.

    `updated_at` é regravado com o PRÓPRIO valor: a coluna tem `onupdate`, e
    renomear não é atividade. Sem isto, a conversa renomeada pulava para o topo
    de "Hoje" na lista, e o histórico por data deixava de dizer quando o médico
    de fato conversou.
    """
    resultado = await db.execute(
        update(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user.id,
            Conversation.status.is_(True),
        )
        .values(title=body.title, updated_at=Conversation.updated_at)
        .returning(Conversation)
    )
    conv = resultado.scalar_one_or_none()
    if not conv:
        # 404 e não 403 para conversa de outro: não confirmar que o id existe.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada")
    await db.commit()
    return conv


@router.get("/{conversation_id}", response_model=ConversationDetail)
@limiter.limit("60/minute")
async def get_conversation(
    request: Request,
    conversation_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
):
    conv_result = await db.execute(
        select(Conversation)
        .where(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user.id,
            Conversation.status.is_(True),
        )
    )
    conv = conv_result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversa não encontrada")

    interactions_result = await db.execute(
        select(Interaction)
        .where(Interaction.conversation_id == conv.id)
        .order_by(Interaction.started_at)
        .offset((page - 1) * page_size)
        .limit(page_size)
        .options(selectinload(Interaction.responses))
    )
    interactions = interactions_result.scalars().all()

    # Anexos de todas as interações da página numa consulta só — buscar por
    # interação daria uma query por mensagem numa conversa longa.
    anexos_por_interacao: dict = {}
    if interactions:
        # Projeção explícita, e NÃO `select(FileExtraction)`.
        #
        # A entidade inteira traz `image_base64` (uma imagem de 5 MB vira ~7 MB
        # em base64) e `extracted_text` (até 50 mil caracteres) — colunas que
        # esta rota não usa: `AttachmentOut` tem três campos, e o docstring dele
        # já dizia que "o base64 da imagem não deve trafegar de volta na
        # listagem da conversa". A intenção estava escrita, mas o SELECT trazia
        # tudo do banco assim mesmo, e o Pydantic descartava depois.
        #
        # Abrir uma conversa com cinco imagens transferia dezenas de MB do
        # Postgres para a aplicação, para jogá-los fora.
        anexos_result = await db.execute(
            select(
                FileExtraction.id,
                FileExtraction.file_name,
                FileExtraction.file_type,
                FileExtraction.interaction_id,
            ).where(
                FileExtraction.interaction_id.in_([i.id for i in interactions]),
                FileExtraction.user_id == current_user.id,
            )
        )
        for extraction in anexos_result:
            anexos_por_interacao.setdefault(extraction.interaction_id, []).append(
                AttachmentOut(
                    id=extraction.id,
                    file_name=extraction.file_name,
                    file_type=extraction.file_type,
                )
            )

    messages: list[ConversationMessage] = []
    for interaction in interactions:
        messages.append(ConversationMessage(
            role="user",
            content=_texto_da_bolha(interaction.prompt_text, anexos_por_interacao.get(interaction.id)),
            attachments=anexos_por_interacao.get(interaction.id, []),
        ))

        if conv.feature == "AGREGADOR":
            for resp in sorted(interaction.responses, key=lambda r: r.created_at):
                if not resp.error_message:
                    citations, pubmed = read_response_metadata(resp.extra_metadata)
                    messages.append(ConversationMessage(
                        role="assistant",
                        content=resp.response_text,
                        mode=resp.model_used,
                        citations=citations,
                        pubmed_validation=pubmed,
                        is_fallback=bool(resp.is_fallback),
                    ))
        else:
            # ORQUESTRADOR — single response, mode comes from interaction
            for resp in sorted(interaction.responses, key=lambda r: r.created_at):
                if not resp.error_message:
                    citations, pubmed = read_response_metadata(resp.extra_metadata)
                    messages.append(ConversationMessage(
                        role="assistant",
                        content=resp.response_text,
                        mode=interaction.mode,
                        citations=citations,
                        pubmed_validation=pubmed,
                        is_fallback=bool(resp.is_fallback),
                    ))
                    break

    folder_name = None
    if conv.folder_id:
        folder_name = (await db.execute(
            select(Folder.name).where(
                Folder.id == conv.folder_id,
                Folder.user_id == current_user.id,
            )
        )).scalar_one_or_none()

    return ConversationDetail(
        id=conv.id,
        title=conv.title,
        feature=conv.feature,
        folder_id=conv.folder_id,
        folder_name=folder_name,
        messages=messages,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )
