from datetime import datetime
import chromadb
import os

DATA_DIR = os.path.expanduser("~/.local/share/chatbot_data")
os.makedirs(DATA_DIR, exist_ok=True)

APP_DB_PATH = os.path.join(DATA_DIR, "chroma_db")
client = chromadb.PersistentClient(path=APP_DB_PATH)
collection = client.get_or_create_collection(name='user_docs')


def chunk_text(text: str, chunk_size: int = 50, overlap: int = 10) -> list[str]:
    words = text.split()
    CONTEXT = []
    for word in range(0, len(words), chunk_size - overlap):
        CONTEXT.append(" ".join(words[word:word + chunk_size]))
    return CONTEXT


def ingest_text(text: str, user_id: str, filename: str):
    chunks = chunk_text(text)
    if not chunks:
        return

    clean_user = str(user_id).strip()
    metadatas = [{"user_id": clean_user, "source": filename} for _ in chunks]
    ids = [f"{clean_user}_{filename}_chunk_{i}" for i in range(len(chunks))]
    collection.upsert(documents=chunks, metadatas=metadatas, ids=ids)
    print(f"[INGEST] user={clean_user!r} | chunks={len(chunks)} | total_in_db={collection.count()}")


def retrieve_context(query: str, user_id: str, filename: str | None = None,k: int = 4) -> str:
    clean_user = str(user_id).strip()
    print(f"[RETRIEVE] user={clean_user!r} | total_in_db={collection.count()}")
    if filename:
        where_filter = {"$and": [{"user_id": clean_user}, {"source": filename}]}
    if not filename:
        where_filter = {"user_id": clean_user}

    results = collection.query(query_texts=[query], n_results=k, where=where_filter)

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
    collection.delete(where={"user_id": user_id})