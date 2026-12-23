"""
Médico 360 — Endpoints do módulo de Notícias.

Tudo aqui exige usuário autenticado. A versão anterior identificava o aluno por
`?email=` na query string, sem verificação de posse — aceitável quando o módulo
só listava posts públicos, inviável agora: o feed é personalizado, e um
identificador forjável significaria ler (e alterar) os temas de outra pessoa.
O SSO de embed (`/auth/embed/token`) já resolve identidade dentro do LMS.

Os endpoints administrativos ficam sob checagem de role, e não mais atrás de uma
`ADMIN_API_KEY` própria — uma credencial a menos para vazar.
"""

import html
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.limiter import limiter
from app.medicina import identidade
from app.models.models import User, UserPreference
from app.models.news import (
    Article,
    ArticleStatus,
    ArticleTopic,
    Favorite,
    Topic,
    TopicFeedback,
    UserTopic,
)
from app.news.schemas.news_schemas import (
    AgendaDigest,
    ArticleDetailOut,
    CompartilhamentoOut,
    FavoritosOut,
    FavoritoToggleIn,
    FeedOut,
    HighlightOut,
    LinkDeCompartilharOut,
    MeusTemasIn,
    MeusTemasOut,
    NaoInteressaIn,
    PalavraChaveIn,
    PalavraChaveOut,
    PreferenciasNoticiasIn,
    PreferenciasNoticiasOut,
    PreviaPalavraChaveOut,
    TemaCasadoOut,
    TemaOut,
    TemaSugeridoOut,
)
from app.news.services import news_compartilhar, news_digest_agenda, news_feed_service, news_keyword_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/news", tags=["news"])

# Teto de favoritos por usuário. Folgado o bastante para não atrapalhar uso real
# — são poucos destaques publicados por semana.
MAX_FAVORITOS = 500

TAMANHO_RESUMO = 240
_TAGS_HTML = re.compile(r"<[^>]+>")


def _resumo(body_html: str | None) -> str | None:
    """
    Texto puro das primeiras linhas do post, para o card da listagem.

    Regex e não um parser de HTML: o corpo é gerado pelo nosso próprio redator,
    com um conjunto restrito de tags (`<p>`, `<strong>`, `<ul>`, `<li>`), e o
    resultado é renderizado como TEXTO no card, nunca como HTML. Um parser aqui
    seria uma dependência a mais para o mesmo resultado.
    """
    if not body_html:
        return None
    texto = _TAGS_HTML.sub(" ", body_html)
    # Depois de tirar as tags, e não antes: um `&lt;p&gt;` escrito no texto
    # viraria tag e sumiria. A tela mostra isto como texto, então `&lt;` tem de
    # chegar como `<` (C17 do plano-correcoes-2).
    texto = html.unescape(texto)
    texto = " ".join(texto.split())
    return texto[:TAMANHO_RESUMO] + ("…" if len(texto) > TAMANHO_RESUMO else "")


async def _preferencias(db: AsyncSession, user: User) -> UserPreference:
    prefs = await db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    if prefs is None:
        prefs = UserPreference(user_id=user.id, notification_prefs={}, ui_settings={})
        db.add(prefs)
        await db.flush()
    return prefs


# ── Feed ─────────────────────────────────────────────────────────────────────

@router.get("/highlights", response_model=FeedOut)
async def listar_highlights(
    # O "carregar mais" da tela pede 30, 60, 90... A janela do feed é de 30
    # dias, que dá bem menos que isto por médico.
    limite: int = Query(default=30, ge=1, le=300),
    todos: bool = Query(
        default=False,
        description=(
            "Ignora o filtro por temas e devolve tudo que foi publicado. É a "
            "válvula que impede o filtro de virar caixa-preta."
        ),
    ),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FeedOut:
    itens, motivo = await news_feed_service.montar_feed(db, user, limite=limite, todos=todos)

    return FeedOut(
        itens=[
            HighlightOut(
                id=i.article.id,
                journal_slug=i.article.journal_slug,
                rewritten_title=i.article.rewritten_title,
                resumo=_resumo(i.article.rewritten_body),
                source_url=i.article.source_url,
                published_date=i.article.published_date,
                visible_at=i.article.visible_at,
                temas=[TemaCasadoOut(slug=s, nome_pt=n) for s, n in i.temas],
                palavras=i.palavras,
                preenchimento=i.preenchimento,
                score=i.score,
                card=i.article.card,
            )
            for i in itens
        ],
        motivo_vazio=motivo,
    )


@router.get("/articles/{article_id}", response_model=ArticleDetailOut)
async def detalhe_artigo(
    article_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Article:
    """
    Corpo do post. Desde que o WordPress saiu, o texto vem daqui — é o mesmo
    conteúdo que já estava no Postgres, agora sem um CMS no meio do caminho.
    """
    article = await db.scalar(
        select(Article).where(
            Article.id == article_id,
            Article.status == ArticleStatus.PUBLISHED.value,
        )
    )
    if article is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Destaque não encontrado")
    return article


# ── Compartilhar fora do app ─────────────────────────────────────────────────


async def _publicado(db: AsyncSession, article_id: int) -> Article:
    article = await db.scalar(
        select(Article).where(Article.id == article_id, Article.status == ArticleStatus.PUBLISHED.value)
    )
    if article is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Destaque não encontrado")
    return article


@router.post("/articles/{article_id}/compartilhar", response_model=LinkDeCompartilharOut)
async def link_de_compartilhar(
    article_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> LinkDeCompartilharOut:
    """Token para abrir a peça no navegador do celular. Ver `news_compartilhar`."""
    await _publicado(db, article_id)
    return LinkDeCompartilharOut(token=news_compartilhar.emitir(article_id))


@router.get("/compartilhar/{token}", response_model=CompartilhamentoOut)
@limiter.limit("60/minute")
async def compartilhamento(
    request: Request,
    token: str,
    db: AsyncSession = Depends(get_db),
) -> CompartilhamentoOut:
    """Público: a página de compartilhar abre no navegador, sem a sessão do app.
    O token assinado é a autorização, e só dá o que vai na imagem."""
    article = await _publicado(db, news_compartilhar.ler(token))
    assunto = await db.scalar(
        select(Topic.nome_pt)
        .join(ArticleTopic, ArticleTopic.topic_id == Topic.id)
        .where(ArticleTopic.article_id == article.id)
        .order_by(ArticleTopic.score.desc())
        .limit(1)
    )
    return CompartilhamentoOut(
        id=article.id,
        journal_slug=article.journal_slug,
        rewritten_title=article.rewritten_title,
        source_url=article.source_url,
        published_date=article.published_date,
        visible_at=article.visible_at,
        card=article.card,
        assunto=assunto,
    )


@router.get("/compartilhar/{token}/abrir")
@limiter.limit("60/minute")
async def abrir_compartilhamento(request: Request, token: str) -> RedirectResponse:
    """Porta de saída do app da Waid para a página de compartilhar.

    O link direto para o domínio do Radar não saía da WebView: o app trata o
    domínio que ele mesmo carrega como "de dentro", e o toque num link
    `target=_blank` para ele não fazia nada (botão morto no celular). Um link
    para OUTRO domínio — como o "Publicação original" — o app abre no navegador
    interno. Este endpoint, no domínio da API, é esse link: confere o token e
    redireciona para a página. O que vem depois do `#` o navegador mantém."""
    news_compartilhar.ler(token)
    destino = f"{get_settings().noticias_url.rstrip('/')}/compartilhar/{token}"
    return RedirectResponse(destino, status_code=status.HTTP_302_FOUND)


# ── Temas ────────────────────────────────────────────────────────────────────

@router.get("/me/topics", response_model=MeusTemasOut)
async def meus_temas(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MeusTemasOut:
    selecionados = list(await db.scalars(
        select(Topic)
        .join(UserTopic, UserTopic.topic_id == Topic.id)
        .where(UserTopic.user_id == user.id)
        .order_by(Topic.nome_pt)
    ))
    disponiveis = list(await db.scalars(
        select(Topic).where(Topic.ativo.is_(True)).order_by(Topic.nome_pt)
    ))
    # Todas as especialidades: quem tem duas residências recebe a união dos dois
    # conjuntos de temas, não a de uma delas.
    sugeridos = await news_feed_service.temas_sugeridos_para(
        db, identidade.rotulos_de_especialidade(user)
    )

    # A amostra é o que faz a tela de escolha mostrar CONTEÚDO, e não só
    # rótulos. Uma query para todos os temas, não uma por tema.
    amostras = await news_feed_service.amostra_por_tema(db, [t.id for t in sugeridos])
    origem, percentuais = await news_feed_service.sugestao_social(db, user.specialty)

    # Com dado social, a ordem passa a ser a dos colegas; sem ele, alfabética.
    if origem == news_feed_service.ORIGEM_SOCIAL:
        sugeridos = sorted(sugeridos, key=lambda t: percentuais.get(t.id, 0), reverse=True)

    prefs = await _preferencias(db, user)
    ja_escolheu = bool((prefs.ui_settings or {}).get("news_topics_escolhidos"))

    return MeusTemasOut(
        ja_escolheu=ja_escolheu,
        selecionados=[TemaOut.model_validate(t) for t in selecionados],
        sugeridos=[
            TemaSugeridoOut(
                id=t.id,
                slug=t.slug,
                nome_pt=t.nome_pt,
                amostra=amostras.get(t.id, []),
                percentual=percentuais.get(t.id),
            )
            for t in sugeridos
        ],
        disponiveis=[TemaOut.model_validate(t) for t in disponiveis],
        origem_sugestao=origem,
        especialidade=user.specialty,
        primeiro_nome=user.name.split()[0] if user.name else None,
    )


@router.put("/me/topics", response_model=MeusTemasOut)
async def salvar_temas(
    body: MeusTemasIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MeusTemasOut:
    validos = set(await db.scalars(
        select(Topic.id).where(Topic.id.in_(body.topic_ids), Topic.ativo.is_(True))
    ))

    await db.execute(delete(UserTopic).where(UserTopic.user_id == user.id))
    for topic_id in validos:
        db.add(UserTopic(user_id=user.id, topic_id=topic_id))

    # Marca a primeira escolha. Sem isso não há como distinguir "escolheu nenhum
    # tema de propósito" de "nunca viu a tela" — e o app abriria a escolha
    # de novo a cada visita de quem deliberadamente não quer filtro.
    prefs = await _preferencias(db, user)
    prefs.ui_settings = {**(prefs.ui_settings or {}), "news_topics_escolhidos": True}

    await db.commit()
    return await meus_temas(user=user, db=db)


# ── Preferências de notificação ──────────────────────────────────────────────

@router.get("/me/preferences", response_model=PreferenciasNoticiasOut)
async def ler_preferencias(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PreferenciasNoticiasOut:
    prefs = await _preferencias(db, user)
    news = (prefs.notification_prefs or {}).get("news", {})
    return PreferenciasNoticiasOut(
        email=bool(news.get("email")),
        # Normaliza na saída: a tela recebe sempre uma agenda válida, mesmo que
        # o JSONB tenha lixo de uma versão anterior.
        agenda=AgendaDigest(**news_digest_agenda.normalizar(news.get("agenda"))),
    )


@router.put("/me/preferences", response_model=PreferenciasNoticiasOut)
async def salvar_preferencias(
    body: PreferenciasNoticiasIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PreferenciasNoticiasOut:
    prefs = await _preferencias(db, user)
    atuais = dict(prefs.notification_prefs or {})
    news = {**atuais.get("news", {}), "email": body.email}

    # CAMPO AUSENTE = NÃO MEXA. Um cliente que só mande `email` (versão antiga
    # da tela, ou o botão de desligar) não pode APAGAR a agenda que a pessoa
    # escolheu — ela voltaria ao padrão em silêncio e passaria a receber em
    # outro horário. Mesma regra do PUT de pastas.
    if body.agenda is not None:
        news["agenda"] = news_digest_agenda.normalizar(body.agenda.model_dump())

    atuais["news"] = news
    prefs.notification_prefs = atuais
    await db.commit()
    return PreferenciasNoticiasOut(
        email=body.email,
        agenda=AgendaDigest(**news_digest_agenda.normalizar(news.get("agenda"))),
    )


# ── Favoritos ────────────────────────────────────────────────────────────────

@router.get("/favorites", response_model=FavoritosOut)
async def listar_favoritos(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FavoritosOut:
    ids = list(await db.scalars(select(Favorite.article_id).where(Favorite.user_id == user.id)))
    return FavoritosOut(article_ids=ids)


@router.post("/favorites/toggle", response_model=FavoritosOut)
async def alternar_favorito(
    body: FavoritoToggleIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FavoritosOut:
    existe = await db.scalar(select(Article.id).where(Article.id == body.article_id))
    if not existe:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Destaque não encontrado")

    atual = await db.scalar(
        select(Favorite.id).where(
            Favorite.user_id == user.id, Favorite.article_id == body.article_id
        )
    )
    if atual:
        await db.execute(delete(Favorite).where(Favorite.id == atual))
    else:
        # `count()` no banco, e não `len()` sobre a lista: trazer até 500 UUIDs
        # para contá-los em Python é o caso-livro de carregar coleção inteira
        # para saber o tamanho dela.
        quantos = await db.scalar(
            select(func.count()).select_from(Favorite).where(Favorite.user_id == user.id)
        )
        if quantos >= MAX_FAVORITOS:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Limite de favoritos atingido")
        try:
            db.add(Favorite(user_id=user.id, article_id=body.article_id))
            await db.flush()
        except IntegrityError:
            # Corrida rara: outra requisição favoritou no meio tempo. Não é erro
            # para o usuário — o estado final é o que ele pediu.
            await db.rollback()

    await db.commit()
    ids = list(await db.scalars(select(Favorite.article_id).where(Favorite.user_id == user.id)))
    return FavoritosOut(article_ids=ids)


# ── Feedback de relevância ───────────────────────────────────────────────────

@router.post("/feedback/nao-interessa", status_code=status.HTTP_204_NO_CONTENT)
async def nao_interessa(
    body: NaoInteressaIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """
    "Não é do meu interesse".

    É a única fonte de dado real para corrigir o mapeamento tema<->especialidade.
    Sem ela, ajustar a taxonomia depois seria palpite — e a taxonomia é o que
    define se o filtro acerta ou não.
    """
    topic_id = None
    if body.topic_slug:
        topic_id = await db.scalar(select(Topic.id).where(Topic.slug == body.topic_slug))

    db.add(TopicFeedback(
        user_id=user.id,
        article_id=body.article_id,
        topic_id=topic_id,
        specialty=user.specialty,
    ))
    try:
        await db.commit()
    except IntegrityError:
        # Já havia reclamado deste artigo. Reclamar duas vezes não é erro.
        await db.rollback()


# ── Palavras-chave ───────────────────────────────────────────────────────────

@router.get("/me/keywords", response_model=list[PalavraChaveOut])
async def listar_palavras(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PalavraChaveOut]:
    """
    Os termos que a pessoa acompanha, cada um com quantos destaques traz HOJE.

    A contagem vem junto de propósito: um termo que parou de casar com qualquer
    coisa fica visível como tal na tela, em vez de silenciosamente não entregar
    nada. Sem isso, palavra-chave é um ato de fé.
    """
    termos = await news_keyword_service.listar(db, user.id)
    # Uma query para todos os termos, e não uma por termo: esta rota também
    # responde ao adicionar e ao remover, então o N+1 era pago a cada mexida.
    contagens = await news_keyword_service.contar_destaques_em_lote(
        db, [k.termo for k in termos]
    )
    return [
        PalavraChaveOut(termo=k.termo, destaques=contagens.get(k.termo, 0))
        for k in termos
    ]


@router.get("/keywords/preview", response_model=PreviaPalavraChaveOut)
async def prever_palavra(
    termo: str = Query(min_length=1, max_length=80),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PreviaPalavraChaveOut:
    """
    Quantos destaques o termo traria, ANTES de salvar.

    É a peça que mata a falha silenciosa no nascimento: quem digita "IC" vê zero
    na hora e corrige para "insuficiência cardíaca", em vez de descobrir em duas
    semanas que nunca chegou nada e concluir que o produto não presta.
    """
    try:
        limpo = news_keyword_service.validar(termo)
    except news_keyword_service.TermoInvalido as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    return PreviaPalavraChaveOut(
        termo=limpo,
        destaques=await news_keyword_service.contar_destaques(db, limpo),
    )


@router.post("/me/keywords", response_model=list[PalavraChaveOut], status_code=status.HTTP_201_CREATED)
async def adicionar_palavra(
    body: PalavraChaveIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PalavraChaveOut]:
    try:
        await news_keyword_service.adicionar(db, user.id, body.termo)
    except news_keyword_service.TermoInvalido as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    await db.commit()
    return await listar_palavras(user=user, db=db)


@router.delete("/me/keywords/{termo}", response_model=list[PalavraChaveOut])
async def remover_palavra(
    termo: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PalavraChaveOut]:
    await news_keyword_service.remover(db, user.id, termo)
    await db.commit()
    return await listar_palavras(user=user, db=db)


# ── Administração do pipeline ────────────────────────────────────────────────

def _exigir_admin(user: User) -> None:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requer perfil administrador")


@router.post("/admin/pipeline")
async def rodar_pipeline(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Dispara coleta + tagging + redação sob demanda, fora do horário agendado."""
    _exigir_admin(user)

    from app.news.services import news_agendado

    try:
        return await news_agendado.rodar_pipeline(db)
    except Exception:
        logger.exception("Falha ao executar o pipeline de notícias manualmente")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Falha ao executar o pipeline")
