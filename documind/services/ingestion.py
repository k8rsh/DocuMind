import hashlib
import re
import pymupdf as fitz
from dataclasses import dataclass

class IngestionError(ValueError):
    pass

@dataclass
class ExtractedChunk:
    chunk_index: int
    page_number: int
    content: str

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def extract_pages(data: bytes) -> list[tuple[int, str]]:
    if not data:
        raise IngestionError("Uploaded PDF is empty")
    try:
        with fitz.open(stream=data, filetype="pdf") as pdf:
            if pdf.is_encrypted:
                raise IngestionError("Encrypted PDFs are not supported")
            return [(i + 1, page.get_text("text")) for i, page in enumerate(pdf)]
    except IngestionError:
        raise
    except Exception as exc:
        raise IngestionError("Invalid or unreadable PDF") from exc

def chunk_pages(pages: list[tuple[int, str]], size: int, overlap: int) -> list[ExtractedChunk]:
    if size < 100:
        raise ValueError("chunk size must be at least 100 characters")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap must be >= 0 and smaller than chunk size")
    result, idx = [], 0
    step = size - overlap
    for page_num, raw in pages:
        text = re.sub(r"\s+", " ", raw).strip()
        if not text:
            continue
        start = 0
        while start < len(text):
            part = text[start:start + size].strip()
            if part:
                result.append(ExtractedChunk(idx, page_num, part))
                idx += 1
            if start + size >= len(text):
                break
            start += step
    return result
