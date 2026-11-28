import chromadb
from chromadb.errors import NotFoundError
from chromadb.utils.embedding_functions.chroma_langchain_embedding_function import (
    create_langchain_embedding,
)
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from ..config import DATA_DIR

CHROMA_DB_PATH = str(DATA_DIR / "chroma_db")
COLLECTION_NAME = "user_docs"

gemini_embeddings = GoogleGenerativeAIEmbeddings(model="models/text-embedding-004")
embedding_function = create_langchain_embedding(gemini_embeddings)
client = chromadb.PersistentClient(path=CHROMA_DB_PATH)


def _open_collection():
    metadata = {"hnsw:space": "cosine"}

    try:
        existing = client.get_collection(COLLECTION_NAME, embedding_function=None)
    except (NotFoundError, ValueError):
        existing = None

    if existing is not None:
        ef_config = (existing.configuration_json or {}).get("embedding_function") or {}
        # A collection embedded with Chroma's default model has incompatible
        # vector dimensions, so it has to be rebuilt for Gemini embeddings.
        if ef_config.get("name") not in (None, "langchain"):
            print(
                f"[RAG] Rebuilding {COLLECTION_NAME!r}: previously used "
                f"embedding model {ef_config.get('name')!r}"
            )
            client.delete_collection(COLLECTION_NAME)

    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=embedding_function,
        metadata=metadata,
    )


collection = _open_collection()


def chunk_text(text: str, chunk_size: int = 50, overlap: int = 10) -> list[str]:
    """Split text into overlapping word windows for document ingestion.

    Pure helper: it never embeds, stores, or retrieves anything, and it is not exposed as a Gemini tool.
    """
    words = text.split()
    CONTEXT = []
    for word in range(0, len(words), chunk_size - overlap):
        CONTEXT.append(" ".join(words[word:word + chunk_size]))
    return CONTEXT


def ingest_text(text: str, user_id: str, filename: str):
    """Chunk, embed with Gemini, and upsert one uploaded document into the user's ChromaDB store.

    Call only after an authenticated file upload. Do not use it to answer questions or to inspect what is already stored.
    """
    chunks = chunk_text(text)
    if not chunks:
        return

    clean_user = str(user_id).strip()
    metadatas = [{"user_id": clean_user, "source": filename} for _ in chunks]
    ids = [f"{clean_user}_{filename}_chunk_{i}" for i in range(len(chunks))]
    collection.upsert(documents=chunks, metadatas=metadatas, ids=ids)
    print(f"[INGEST] user={clean_user!r} | chunks={len(chunks)} | total_in_db={collection.count()}")


def retrieve_context(query: str, user_id: str, filename: str | None = None,k: int = 4) -> str:
    """Embed a query with Gemini and return the user's closest document chunks, or the exact string 'No context available'.

    Restricts results to the given user and, when provided, one exact filename; it never writes data or invents facts.

    This is a read-only helper, not a Gemini tool: the tools in tools.py decide when retrieval is appropriate.
    """
    clean_user = str(user_id).strip()
    print(f"[RETRIEVE] user={clean_user!r} | total_in_db={collection.count()}")
    if filename:
        where_filter = {"$and": [{"user_id": clean_user}, {"source": filename}]}
    if not filename:
        where_filter = {"user_id": clean_user}

    query_embedding = gemini_embeddings.embed_query(query)
    results = collection.query(
        query_embeddings=[query_embedding], n_results=k, where=where_filter
    )

    if not results["documents"] or not results["documents"][0]:
        print(f"[RETRIEVE] user={clean_user!r} | 0 docs found in collection!")
        return "No context available"


    docs = results["documents"][0]
    distances = results["distances"][0]
    metas = results['metadatas'][0]
    CONTEXT = [doc for doc, dist, meta in zip(docs, distances, metas) if dist < 1.7]
    print(f"[RETRIEVE] distances={distances}")

    if CONTEXT:
        return "\n---\n".join(CONTEXT)

    return "No context available"

def delete_user_docs(user_id: str):
    """Delete every ChromaDB chunk belonging to one user.

    Used only by account deletion; never call it from chat tools or retrieval.
    """
    collection.delete(where={"user_id": user_id})
