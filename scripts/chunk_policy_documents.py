from pathlib import Path

from opspilot.knowledge.loader import PolicyDocumentLoader
from opspilot.knowledge.chunker import chunk_document

def main() -> None:
    project_root = (Path(__file__).resolve().parents[1])

    policy_directory = project_root / "knowledge" / "policies"

    loader = PolicyDocumentLoader(directory=policy_directory)
    documents = loader.load()

    all_chunks = []

    for document in documents:
        chunks = chunk_document(document)

        all_chunks.extend(chunks)

        print("="*60)
        print(f"Document: {document.metadata.title}")
        print(f"Chunks: {len(chunks)}")

        for chunk in chunks:
            print("-"*60)
            print(f"Chunk ID: {chunk.chunk_id}")
            print(f"Section: {chunk.section}")
            print(f"Index: {chunk.chunk_index}")
            print(f"Words: {chunk.word_count}")
            print(f"Offsets: {chunk.start_char}-{chunk.end_char}")
            print(f"Content: {chunk.content}")
    print("="*60)
    print(f"Total chunks: {len(all_chunks)}")
    print(f"Total documents: {len(documents)}")

if __name__ == "__main__":
    main()
