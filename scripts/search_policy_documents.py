from datetime import date
from math import hypot
from pathlib import Path

from opspilot.knowledge.loader import PolicyDocumentLoader
from opspilot.knowledge.chunker import chunk_document
from opspilot.knowledge.embeddings import LocalEmbeddingModel, embed_chunks
from opspilot.knowledge.similarity import rank_chunks

def main() -> None:
    project_root = Path(__file__).resolve().parents[1]

    policy_directory = project_root / "knowledge" / "policies"

    loader = PolicyDocumentLoader(directory=policy_directory)
    documents = loader.load()

    today = date.today()

    documents = [document for document in documents if document.metadata.status == "active" and document.metadata.effective_from <= today]

    chunks = [chunk for document in documents for chunk in chunk_document(document)]

    print(f"Documents: {len(documents)}")
    print(f"Chunks: {len(chunks)}")

    if not chunks:
        print("No eligible policy chunks")
        return
    
    print("Loading embedding model...")

    model = LocalEmbeddingModel()

    print(f"Model: {model.model_key}")
    print(f"Dimensions: {model.dimensions}")
    print(f"Max tokens: {model.max_tokens}")

    print("Generating embeddings...")

    embedded_chunks = embed_chunks(chunks, model)
    print(f"Generated {len(embedded_chunks)} embeddings")

    first_vector = embedded_chunks[0].vector

    print(f"Vector length: {len(first_vector)}")
    print(f"Vector preview: {first_vector[:5]}")
    print(f"Vector norm: {hypot(*first_vector):.6f}")

    while True:
        query = input("\nEnter your question (or exit): ").strip()

        if query.lower() == "exit":
            break

        if not query:
            continue

        results = rank_chunks(query=query, chunks=embedded_chunks, model=model, top_k=3)

        for index, result in enumerate(results, start=1):
            chunk = result.embedded_chunk.chunk

            print("-"*60)
            print(f"Rank: {index}")
            print(f"Score: {result.score:.4f}")
            print(f"Policy: {chunk.metadata.title}")
            print(f"Document ID: {chunk.metadata.document_id}")
            print(f"Version: {chunk.metadata.version}")
            print(f"Section: {chunk.section}")
            print(f"\n{chunk.content}")

if __name__ == "__main__":
    main()