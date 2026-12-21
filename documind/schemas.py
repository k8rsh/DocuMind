from pydantic import BaseModel, Field, field_validator
from documind.config import settings

class DocumentOut(BaseModel):
    id: int
    filename: str
    page_count: int
    chunk_count: int
    created_at: str

class QueryRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    top_k: int = Field(default=settings.default_top_k, ge=1, le=20)
    document_ids: list[int] | None = None

    @field_validator("question", mode="before")
    @classmethod
    def trim_question(cls, value):
        return value.strip() if isinstance(value, str) else value

class SourceOut(BaseModel):
    document_id: int
    filename: str
    page_number: int
    chunk_index: int
    score: float
    text: str

class QueryResponse(BaseModel):
    answer: str
    mode: str
    answerability: dict[str, str]
    sources: list[SourceOut]
    candidates: list[SourceOut]
