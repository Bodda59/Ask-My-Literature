from app.config import Settings
from app.services.embeddings import BgeM3Embeddings


def test_auto_embedding_device_uses_cpu_when_cuda_is_unavailable(monkeypatch, tmp_path):
    import torch

    selected_devices: list[str] = []

    class FakeSentenceTransformer:
        def __init__(self, _model_name: str, device: str) -> None:
            selected_devices.append(device)

        def get_sentence_embedding_dimension(self) -> int:
            return 1024

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr("sentence_transformers.SentenceTransformer", FakeSentenceTransformer)
    settings = Settings(
        _env_file=None,
        embedding_device="auto",
        qdrant_path=tmp_path / "vectors",
    )

    BgeM3Embeddings(settings).load()

    assert selected_devices == ["cpu"]
