import argparse
from collections import Counter
from pathlib import Path
from time import perf_counter

from sqlalchemy import text

from opspilot.db.database import SessionLocal
from opspilot.knowledge.loader import PolicyDocumentLoader
from opspilot.knowledge.embeddings import LocalEmbeddingModel
from opspilot.knowledge.ingestion import IngestionService
from opspilot.repositories.knowledge import PostgresKnowledgeRepository

def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest Opspilot policy documents")
    parser.add_argument("--expected-db", default="opspilot", help="Expected target database")

    args = parser.parse_args()

    started_at = perf_counter()

    # Verify the target database
    with SessionLocal() as session:
        database_name = session.scalar(text("SELECT current_database()"))
        if database_name != args.expected_db:
            raise RuntimeError(f"Expected database {args.expected_db}, connected to {database_name}")

    project_root = Path(__file__).resolve().parents[1]
    policy_directory = project_root / "knowledge" / "policies"
    loader = PolicyDocumentLoader(directory=policy_directory)
    documents = loader.load()

    print(f"Database: {database_name}")
    print(f"Manifest documents: {len(documents)}")
    print("Loading embedding model...")

    model = LocalEmbeddingModel()
    repository = PostgresKnowledgeRepository(session_factory=SessionLocal)
    service = IngestionService(repository=repository, model=model)

    print("Starting ingestion...")
    results = service.ingest(documents)
    for result in results:
        print("-" * 60)
        print(f"Document: {result.document_id} v{result.version}")
        print(f"Action: {result.action}")
        print(f"Chunks: {result.chunk_count}")

        print(f"Embeddings generated: {result.embeddings_generated}")
    
    counts = Counter(result.action for result in results)

    total_chunks = sum(result.chunk_count for result in results)
    total_embeddings = sum(result.embeddings_generated for result in results)

    elapsed = perf_counter() - started_at

    print("=" * 60)
    print("INGESTION SUMMARY")
    print("=" * 60)

    print(f"Documents: {len(results)}")
    print(f"Inserted: {counts['inserted']}")
    print(f"Rebuilt: {counts['rebuilt']}")
    print(f"Metadata updated: {counts['metadata_updated']}")
    print(f"Skipped: {counts['skipped']}")

    print(f"Manifest chunks: {total_chunks}")
    print(f"Embeddings generated: {total_embeddings}")
    print(f"Duration: {elapsed:.2f} seconds")

if __name__ == "__main__":
    main()