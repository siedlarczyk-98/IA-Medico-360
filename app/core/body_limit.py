"""
Recusa corpo de requisição grande demais ANTES de recebê-lo.

Sem isto o servidor aceitava qualquer tamanho. No upload, o framework grava o
corpo multipart inteiro (em memória até 1 MB, depois em disco) antes de o handler
rodar, e o handler ainda o lia todo para a memória para só então medir: um envio
de 1 GB custava 1 GB antes do "arquivo maior que 10 MB". Nas rotas JSON o corpo
vai inteiro para a memória ao ser interpretado. Um único cliente derrubava o
container.

Duas checagens. A primeira é pelo cabeçalho `Content-Length`, que todo
navegador manda em `fetch` com corpo — barata e antes de ler um byte. A segunda
conta os bytes que chegam de fato, para o corpo SEM o cabeçalho (transferência
em blocos): antes ele passava, e um POST JSON em blocos era lido inteiro para a
memória. Passou do limite, a leitura do corpo levanta 413 no meio do caminho.

Só o `receive` é embrulhado; o `send` só é observado (para saber se a resposta
já começou), sem tocar nas mensagens — o stream do orquestrador passa intacto.

ASGI puro, não `BaseHTTPMiddleware`: esta última envolve o corpo num stream
próprio e interfere nas respostas em streaming do orquestrador.
"""

import json

from starlette.exceptions import HTTPException

from app.services.file_extractor_service import MAX_FILE_BYTES

PREFIXO_DE_UPLOAD = "/api/v1/uploads"
# O multipart embrulha o arquivo em fronteiras e cabeçalhos de parte.
LIMITE_UPLOAD = MAX_FILE_BYTES + 1024 * 1024
# Nenhuma rota JSON chega perto: o prompt tem teto de caracteres e anexos viajam
# por `file_id`, não no corpo.
LIMITE_GERAL = 2 * 1024 * 1024


def _detalhe(limite: int) -> str:
    return f"Requisição grande demais (limite de {limite // (1024 * 1024)} MB)."


class CorpoGrandeDemais(HTTPException):
    """Levantada pela leitura do corpo ao passar do limite.

    É `HTTPException` de propósito: o FastAPI repassa esse tipo quando ele surge
    ao interpretar o corpo (qualquer outro vira 400 "error parsing the body"), e
    o tratador padrão responde com o 413 e a mensagem.
    """

    def __init__(self, limite: int):
        super().__init__(status_code=413, detail=_detalhe(limite))


class LimiteDeCorpoMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declarado = dict(scope["headers"]).get(b"content-length")
        limite = LIMITE_UPLOAD if scope["path"].startswith(PREFIXO_DE_UPLOAD) else LIMITE_GERAL
        try:
            grande_demais = declarado is not None and int(declarado) > limite
        except ValueError:
            grande_demais = False  # cabeçalho inválido: o servidor HTTP já recusa

        if grande_demais:
            await self._recusar(send, limite)
            return

        recebidos = 0
        resposta_comecou = False

        async def receive_contado():
            nonlocal recebidos
            mensagem = await receive()
            if mensagem["type"] == "http.request":
                recebidos += len(mensagem.get("body", b""))
                if recebidos > limite:
                    raise CorpoGrandeDemais(limite)
            return mensagem

        async def send_observado(mensagem):
            nonlocal resposta_comecou
            if mensagem["type"] == "http.response.start":
                resposta_comecou = True
            await send(mensagem)

        try:
            await self.app(scope, receive_contado, send_observado)
        except CorpoGrandeDemais:
            # Normalmente o tratador de exceções do FastAPI já respondeu o 413.
            # Isto cobre a leitura fora de uma rota (num middleware, por exemplo).
            if resposta_comecou:
                raise
            await self._recusar(send, limite)

    @staticmethod
    async def _recusar(send, limite: int) -> None:
        corpo = json.dumps({"detail": _detalhe(limite)}, ensure_ascii=False).encode()
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(corpo)).encode()),
            ],
        })
        await send({"type": "http.response.body", "body": corpo})
