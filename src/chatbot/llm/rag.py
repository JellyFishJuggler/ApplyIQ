from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_community.document_loaders import TextLoader
from pgvector.sqlalchemy import Vector
from sqlalchemy import Column, String, Text

from chatbot.database import Base, engine, sessionMaker

import time

gemini_embeddings = GoogleGenerativeAIEmbeddings(
    model="models/gemini-embedding-001",
    batch_size=50,
    output_dimensionality=768,
)


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = {"extend_existing": True}

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True, nullable=False)
    filename = Column(String, index=True, nullable=False)
    content = Column(Text, nullable=False)
    embedding = Column(Vector(768), nullable=False)


Base.metadata.create_all(bind=engine)

def chunk_text(text: str, chunk_size: int = 1200, overlap: int = 120) -> list[str]:
    """Split text into overlapping word windows for document ingestion."""
    words = text.split()
    context = []
    for word in range(0, len(words), chunk_size - overlap):
        context.append(" ".join(words[word : word + chunk_size]))
    return context


def ingest_text(text: str, user_id: str, filename: str):
    """Chunk, embed with Gemini, and upsert one uploaded document into pgvector."""
    chunks = chunk_text(text)
    if not chunks:
        return

    # vectors = gemini_embeddings.embed_documents(chunks)
    vectors = []
    batch_size = 80

    for i in range(0, len(chunks), batch_size):
        if i > 0:
            time.sleep(62)
        vectors.extend(gemini_embeddings.embed_documents(chunks[i: i + batch_size]))

    clean_user = str(user_id).strip()

    with sessionMaker() as db:
        for i, (chunk_str, vector) in enumerate(zip(chunks, vectors)):
            row = DocumentChunk(
                id=f"{clean_user}_{filename}_chunk_{i}",
                user_id=clean_user,
                filename=filename,
                content=chunk_str,
                embedding=vector,
            )
            db.merge(row)
        db.commit()

    print(f"[INGEST] user={clean_user!r} | file={filename!r} | chunks={len(chunks)}")


def retrieve_context(
    query: str, user_id: str, filename: str | None = None, k: int = 4
) -> str:
    """Embed a query with Gemini and return the user's closest document chunks."""
    clean_user = str(user_id).strip()
    query_embedding = gemini_embeddings.embed_query(query)

    with sessionMaker() as db:
        distance_col = DocumentChunk.embedding.cosine_distance(query_embedding).label(
            "distance"
        )
        stmt = db.query(DocumentChunk.content, distance_col).filter(
            DocumentChunk.user_id == clean_user
        )

        if filename:
            stmt = stmt.filter(DocumentChunk.filename == filename)

        results = stmt.order_by(distance_col).limit(k).all()

    if not results:
        print(f"[RETRIEVE] user={clean_user!r} | 0 docs found in table!")
        return "No context available"

    distances = [round(row.distance, 4) for row in results]
    print(f"[RETRIEVE] user={clean_user!r} | distances={distances}")

    context = [row.content for row in results if row.distance < 1.7]
    if context:
        return "\n---\n".join(context)

    return "No context available"


def delete_user_docs(user_id: str):
    """Delete every pgvector chunk belonging to one user."""
    with sessionMaker() as db:
        db.query(DocumentChunk).filter(
            DocumentChunk.user_id == str(user_id).strip()
        ).delete()
        db.commit()