import logging
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import exigir_origem_confiavel, get_current_user
from app.core.database import get_db
from app.core.limiter import limiter
from app.middleware.dlp import sanitize_prompt_async
from app.models.models import FileExtraction, User
from app.services import custo_ia
from app.services.file_extractor_service import (
    ALLOWED_CONTENT_TYPES,
    MAX_EXTRACTED_CHARS,
    MAX_FILE_BYTES,
    MAX_IMAGE_BYTES,
    MODELO_DESCRICAO_IMAGEM,
    FileValidationError,
    aviso_de_extracao,
    extract_docx,
    extract_excel,
    extract_image,
    extract_pdf,
    signature_matches,
)
from app.services.usage_service import check_limit, record_cost

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/uploads", tags=["Uploads"])

# No máximo duas extrações de documento ao mesmo tempo por processo. Sem isto, o
# pool padrão do anyio (40 threads) deixa dez PDFs pesados somarem a memória de
# cada um. Criado na primeira chamada para nascer dentro do event loop.
_LIMITE_EXTRACAO: anyio.CapacityLimiter | None = None


def _limite_extracao() -> anyio.CapacityLimiter:
    global _LIMITE_EXTRACAO
    if _LIMITE_EXTRACAO is None:
        _LIMITE_EXTRACAO = anyio.CapacityLimiter(2)
    return _LIMITE_EXTRACAO


class ExtractResponse(BaseModel):
    file_id: UUID
    file_name: str
    file_type: str
    # Aviso quando a extração não rendeu conteúdo útil — PDF digitalizado, por
    # exemplo. O upload NÃO falha: o médico pode ter motivo para anexar mesmo
    # assim, e bloquear seria decidir por ele. Mas ele precisa saber, senão
    # recebe uma resposta pobre sobre um exame que nunca chegou ao modelo.
    warning: str | None = None


@router.post(
    "/extract",
    response_model=ExtractResponse,
    # `multipart/form-data` é content-type "simples" de CORS: um `<form>`
    # cross-site chega aqui SEM preflight, levando o cookie de sessão junto.
    # Esta é a única rota do projeto nessa situação — ver
    # `exigir_origem_confiavel`.
    dependencies=[Depends(exigir_origem_confiavel)],
)
@limiter.limit("20/minute")
async def extract_file(
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Recebe um arquivo, extrai o texto e salva no banco.
    Retorna um file_id que o frontend passa ao Orquestrador/Agregador.
    O backend injeta o contexto do arquivo no prompt internamente,
    evitando que o limite de 4000 chars do campo prompt seja excedido.
    """
    await check_limit(db, user)

    content_type = (file.content_type or "").split(";")[0].strip()

    if content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=415,
            detail=(
                f"Tipo de arquivo não suportado: '{content_type}'. "
                "Use PDF, DOCX, XLSX, JPEG, PNG ou WEBP."
            ),
        )

    is_image = ALLOWED_CONTENT_TYPES[content_type] == "image"
    size_limit = MAX_IMAGE_BYTES if is_image else MAX_FILE_BYTES

    # Em BLOCOS, parando no limite. `await file.read()` trazia o arquivo inteiro
    # para a memória e só então media: um envio de 500 MB custava 500 MB de RAM
    # para descobrir que passava de 10. (O corpo gigante em si é barrado antes,
    # pelo `Content-Length`, em `LimiteDeCorpoMiddleware`.)
    blocos: list[bytes] = []
    lidos = 0
    while bloco := await file.read(64 * 1024):
        lidos += len(bloco)
        if lidos > size_limit:
            limit_mb = size_limit // (1024 * 1024)
            raise HTTPException(status_code=413, detail=f"Arquivo maior que {limit_mb} MB.")
        blocos.append(bloco)
    content = b"".join(blocos)

    file_kind = ALLOWED_CONTENT_TYPES[content_type]

    # Valida a assinatura real do arquivo (magic bytes) contra o tipo declarado pelo cliente,
    # que não é confiável.
    if not signature_matches(content, file_kind, content_type):
        raise HTTPException(
            status_code=415,
            detail="O conteúdo do arquivo não corresponde ao tipo declarado.",
        )

    image_b64: str | None = None
    image_mime: str | None = None

    # Parsers de documento são síncronos e CPU-bound — rodam em thread para não
    # bloquear o event loop.
    try:
        if file_kind == "pdf":
            text = await anyio.to_thread.run_sync(extract_pdf, content, limiter=_limite_extracao())
        elif file_kind == "docx":
            text = await anyio.to_thread.run_sync(extract_docx, content, limiter=_limite_extracao())
        elif file_kind == "xlsx":
            text = await anyio.to_thread.run_sync(extract_excel, content, limiter=_limite_extracao())
        else:
            img = await extract_image(content, content_type)
            text = img["description"]
            image_b64 = img["base64"]
            image_mime = img["media_type"]

            # Importado do serviço, e não repetido como literal: o par
            # payload/`calculate_cost` precisa concordar, e um literal divergente
            # faz o custo virar zero sem erro nenhum (`pricing.py`).
            haiku_cost = await custo_ia.registrar(
                db, origem=custo_ia.DESCRICAO_IMAGEM, modelo=MODELO_DESCRICAO_IMAGEM,
                tokens_in=img["tokens_in"], tokens_out=img["tokens_out"], user_id=user.id,
            )
            await record_cost(db, user.id, haiku_cost)
    except FileValidationError as e:
        raise HTTPException(status_code=413, detail=str(e))
    except Exception as e:
        # Arquivo danificado é comportamento normal de usuário: download
        # interrompido, PDF truncado, planilha meio salva. Antes disso subia como
        # 500 — o médico via "Erro interno do servidor" e não sabia que o problema
        # era o arquivo dele, e o Sentry enchia de ruído.
        #
        # O `except` é amplo de propósito: cada parser levanta exceção da sua
        # própria biblioteca (PdfminerException, InvalidFileException, PackageNotFound...)
        # e enumerá-las seria uma lista que envelhece a cada upgrade. Fica em
        # `warning`, não `error`: é problema do arquivo, não da aplicação.
        logger.warning(
            "Falha ao extrair %s: %s: %s", file_kind, type(e).__name__, e,
            extra={"file_kind": file_kind, "erro": type(e).__name__},
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Não consegui ler este arquivo — ele parece danificado ou incompleto. "
                "Tente abrir no seu computador para conferir, ou reenvie."
            ),
        ) from e

    if len(text) > MAX_EXTRACTED_CHARS:
        text = text[:MAX_EXTRACTED_CHARS] + "\n\n[... conteúdo truncado — arquivo muito extenso]"

    # DLP na ESCRITA — era a única porta por onde dado de paciente entrava no
    # banco sem passar pelo DLP. Um laudo laboratorial traz nome, CPF e data de
    # nascimento no cabeçalho, e o nome do arquivo costuma trazer o nome do
    # paciente ("laudo_maria_silva.pdf"). Ficava 180 dias gravado em claro.
    #
    # Mesmo padrão de `folders.py::_limpar_evolucao`: sanitizar na escrita faz o
    # dado identificável deixar de existir, em vez de depender de mascarar em
    # toda leitura futura.
    #
    # Com NER: aqui o texto é do DOCUMENTO do paciente, não resposta de modelo —
    # é exatamente onde nome sem palavra-gatilho aparece.
    text = (await sanitize_prompt_async(text)).sanitized_text
    file_name = (await sanitize_prompt_async(file.filename or "arquivo")).sanitized_text

    extraction = FileExtraction(
        user_id=user.id,
        file_name=file_name,
        file_type=file_kind,
        extracted_text=text,
        image_base64=image_b64,
        image_media_type=image_mime,
    )
    db.add(extraction)
    await db.commit()
    # Sem `refresh`: id e datas nascem no Python e a sessão não expira no
    # commit. O `refresh` relia do banco os ~6,7 MB da imagem recém-gravada.

    return ExtractResponse(
        file_id=extraction.id,
        file_name=extraction.file_name,
        file_type=extraction.file_type,
        warning=aviso_de_extracao(text, file_kind),
    )
