from friday.rag.ingestion import discover_sources
from friday.rag.models import RAGConfig


def test_skip_generated_dependencies_hidden_storage_and_archived_docs(tmp_path):
    for name in ("README.md", "docs/current.md", "docs/archive/historical.md",
                 "frontend/node_modules/package/README.md", ".backup/secret.md",
                 ".venv/library/README.md", "logs/notes.md", "docs/skills/guide.md"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("sample")
    paths = discover_sources(RAGConfig(source_dirs=[str(tmp_path), str(tmp_path / "docs")]))
    assert {p.replace("\\", "/").split("/")[-1] for p in paths} == {"README.md", "current.md", "guide.md"}
    assert len(paths) == 3


def test_markdown_ingestion_can_be_disabled(tmp_path):
    (tmp_path / "README.md").write_text("sample")
    assert discover_sources(RAGConfig(source_dirs=[str(tmp_path)], include_md=False)) == []
