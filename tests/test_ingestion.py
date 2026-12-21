import pytest
from documind.services.ingestion import chunk_pages, extract_pages, IngestionError

def test_chunk_pages_overlap_and_page_metadata():
    chunks = chunk_pages([(3, "a" * 220)], 150, 50)
    assert len(chunks) == 2
    assert chunks[0].page_number == 3
    assert chunks[1].content[:10] == "a" * 10

def test_empty_page_skipped():
    assert chunk_pages([(1, "  ")], 150, 10) == []

def test_bad_overlap():
    with pytest.raises(ValueError):
        chunk_pages([(1, "abc")], 150, 150)

def test_invalid_pdf_rejected():
    with pytest.raises(IngestionError):
        extract_pages(b"not a pdf")
