import argparse
import json

from app.config import get_settings
from app.services.embeddings import BgeM3Embeddings
from app.services.vectorstore import create_vector_store


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect stored paper chunks and vector dimensions.")
    parser.add_argument("--paper-id", required=True, help="Paper UUID to inspect")
    args = parser.parse_args()

    settings = get_settings()
    store = create_vector_store(settings, BgeM3Embeddings(settings))
    try:
        print(json.dumps(store.inspect_paper(args.paper_id), indent=2, default=str))
    finally:
        if store.client is not None:
            store.client.close()


if __name__ == "__main__":
    main()
