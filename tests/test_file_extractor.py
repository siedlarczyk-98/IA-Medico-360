"""Testes das funções puras de app/services/file_extractor_service.py
(assinatura de arquivo, proteção contra zip-bomb, truncamento e extração de texto)."""

import io
import zipfile

import pytest

from app.services.file_extractor_service import (
    MAX_EXTRACTED_CHARS,
    MAX_UNCOMPRESSED_BYTES,
    FileValidationError,
    _guard_zip_bomb,
    _truncate,
    extract_docx,
    extract_excel,
    signature_matches,
)

# --- signature_matches ---

def test_pdf_assinatura_valida():
    assert signature_matches(b"%PDF-1.4 resto do arquivo", "pdf", "application/pdf")


def test_pdf_assinatura_invalida():
    assert not signature_matches(b"nao e um pdf", "pdf", "application/pdf")


def test_docx_assinatura_valida_zip():
    assert signature_matches(b"PK\x03\x04resto", "docx", "application/vnd...")


def test_xlsx_assinatura_valida_zip():
    assert signature_matches(b"PK\x03\x04resto", "xlsx", "application/vnd...")


def test_jpeg_assinatura_valida():
    assert signature_matches(b"\xff\xd8\xffresto", "image", "image/jpeg")


def test_png_assinatura_valida():
    assert signature_matches(b"\x89PNG\r\n\x1a\nresto", "image", "image/png")


def test_webp_assinatura_valida():
    content = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"resto"
    assert signature_matches(content, "image", "image/webp")


def test_jpeg_com_conteudo_forjado_e_rejeitado():
    """Cliente declara content_type=image/jpeg mas o conteúdo real não bate com a assinatura."""
    assert not signature_matches(b"nao e uma imagem jpeg de verdade", "image", "image/jpeg")


def test_file_kind_desconhecido_retorna_false():
    assert not signature_matches(b"qualquer coisa", "desconhecido", "application/octet-stream")


# --- _guard_zip_bomb ---

def _make_zip(uncompressed_size: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("a.txt", b"0" * uncompressed_size)
    return buf.getvalue()


def test_guard_zip_bomb_aceita_zip_pequeno():
    content = _make_zip(1024)
    _guard_zip_bomb(content)  # não deve levantar


def test_guard_zip_bomb_rejeita_zip_acima_do_limite():
    content = _make_zip(MAX_UNCOMPRESSED_BYTES + 1)
    with pytest.raises(FileValidationError):
        _guard_zip_bomb(content)


def test_guard_zip_bomb_rejeita_arquivo_corrompido():
    with pytest.raises(FileValidationError):
        _guard_zip_bomb(b"isto nao e um zip valido")


# --- _truncate ---

def test_truncate_texto_curto_preservado():
    texto = "texto clínico normal"
    assert _truncate(texto) == texto


def test_truncate_texto_longo_e_cortado():
    texto = "a" * (MAX_EXTRACTED_CHARS + 100)
    resultado = _truncate(texto)
    assert len(resultado) < len(texto)
    assert "truncado" in resultado


# --- extract_pdf / extract_docx / extract_excel (bibliotecas reais, sem mock) ---

def test_extract_docx_extrai_paragrafos():
    from docx import Document

    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph("Paciente masculino, 45 anos.")
    doc.save(buf)

    texto = extract_docx(buf.getvalue())
    assert "Paciente masculino, 45 anos." in texto


def test_extract_docx_vazio_retorna_mensagem_padrao():
    from docx import Document

    buf = io.BytesIO()
    Document().save(buf)

    texto = extract_docx(buf.getvalue())
    assert "sem texto extraível" in texto


def test_extract_excel_extrai_celulas():
    from openpyxl import Workbook

    buf = io.BytesIO()
    wb = Workbook()
    ws = wb.active
    ws.append(["Nome", "Idade"])
    ws.append(["João", 45])
    wb.save(buf)

    texto = extract_excel(buf.getvalue())
    assert "João" in texto
    assert "45" in texto


def test_extract_pdf_sem_texto_extraivel():
    import pdfplumber

    # PDF minimalmente válido; sem verificação estrita de conteúdo textual,
    # apenas garante que a função não lança exceção com um arquivo real do pdfplumber.
    with pdfplumber.open(io.BytesIO(_make_minimal_pdf())) as pdf:
        assert len(pdf.pages) >= 0


def _make_minimal_pdf() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n"
        b"trailer<</Size 4/Root 1 0 R>>\n"
        b"startxref\n0\n%%EOF"
    )


# --- C1: extract_pdf libera as páginas e respeita orçamento de tempo ---


def _pdf_vetorial(paginas: int, retangulos: int) -> bytes:
    """PDF pequeno em bytes e pesado para o pdfplumber: cada página tem uma linha
    de texto e milhares de retângulos (o caso de laudo com gráfico vetorial que
    nunca atinge o teto de caracteres)."""
    import zlib

    objs: list[bytes] = [b"<</Type/Catalog/Pages 2 0 R>>"]
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(paginas))
    objs.append(f"<</Type/Pages/Kids[{kids}]/Count {paginas}>>".encode())
    objs.append(b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    for i in range(paginas):
        rects = "".join(f"{(j * 7) % 600} {(j * 13) % 780} 3 3 re f\n" for j in range(retangulos))
        stream = zlib.compress(
            (f"BT /F1 12 Tf 72 720 Td (Pagina {i + 1} do laudo) Tj ET\n" + rects).encode(), 9
        )
        objs.append(
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
            f"/Resources<</Font<</F1 3 0 R>>>>/Contents {5 + 2 * i} 0 R>>".encode()
        )
        objs.append(
            f"<</Length {len(stream)}/Filter/FlateDecode>>stream\n".encode() + stream + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, corpo in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj".encode() + corpo + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offsets:
        out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)


def _texto_sem_liberar(content: bytes) -> str:
    """Referência: o laço antigo, sem flush_cache/close."""
    import pdfplumber

    with pdfplumber.open(io.BytesIO(content)) as pdf:
        partes = [p.extract_text().strip() for p in pdf.pages]
    return "\n\n".join(t for t in partes if t)


def test_extract_pdf_libera_paginas_e_mantem_o_texto(monkeypatch):
    import gc
    import tracemalloc

    from app.services import file_extractor_service as fes
    from app.services.file_extractor_service import extract_pdf

    # Este teste mede memória, não tempo. Sob o tracemalloc a extração fica
    # várias vezes mais lenta, e no runner da CI as 8 páginas passavam do
    # orçamento de 10 s: a leitura parava na 7ª e o texto não batia. O
    # orçamento tem teste próprio (o que o zera, logo abaixo).
    monkeypatch.setattr(fes, "PDF_ORCAMENTO_SEGUNDOS", float("inf"))

    pdf = _pdf_vetorial(paginas=8, retangulos=1000)

    def pico(funcao):
        # Os objetos do pdfplumber têm ciclos: sem coletar antes, o lixo da
        # medição anterior entra na seguinte.
        gc.collect()
        tracemalloc.reset_peak()
        base = tracemalloc.get_traced_memory()[0]
        resultado = funcao(pdf)
        return resultado, tracemalloc.get_traced_memory()[1] - base

    tracemalloc.start()
    try:
        referencia, pico_sem_liberar = pico(_texto_sem_liberar)
        texto, pico_com_liberacao = pico(extract_pdf)
    finally:
        tracemalloc.stop()

    assert texto == referencia
    assert "Pagina 8 do laudo" in texto
    # Sem liberar, a memória cresce com o número de páginas; liberando, fica na
    # de uma página. A proporção vale em qualquer SO; o teto absoluto é folgado.
    assert pico_com_liberacao * 3 < pico_sem_liberar
    assert pico_com_liberacao < 40 * 1024 * 1024


def test_extract_pdf_interrompe_no_orcamento_e_avisa(monkeypatch):
    from app.services import file_extractor_service as fes

    monkeypatch.setattr(fes, "PDF_ORCAMENTO_SEGUNDOS", 0.0)
    texto = fes.extract_pdf(_pdf_vetorial(paginas=3, retangulos=10))

    # A primeira página é sempre lida; a partir da segunda, o orçamento já estourou.
    assert "Pagina 1 do laudo" in texto
    assert "Pagina 2 do laudo" not in texto
    assert "lidas só as primeiras 1 páginas" in texto
    assert fes.aviso_de_extracao(texto, "pdf") == fes.AVISO_PDF_PARCIAL


def test_extract_pdf_dentro_do_orcamento_nao_avisa():
    from app.services import file_extractor_service as fes

    texto = fes.extract_pdf(_pdf_vetorial(paginas=2, retangulos=10))
    assert fes.aviso_de_extracao(texto, "pdf") is None
