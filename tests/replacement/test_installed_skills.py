"""Active plugin files and package provenance are independent evidence."""
import json
from pathlib import Path

from datalens_dev_mcp import runtime_identity as identity
from datalens_dev_mcp.server import dl_server_info


def test_runtime_does_not_claim_installed_skills_from_the_python_version(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATALENS_PLUGIN_ROOT", raising=False)
    monkeypatch.delenv("CODEX_PLUGIN_ROOT", raising=False)
    make_plugin(tmp_path)
    assert identity.observed_skills()["skills_version"] is None
    assert "skills_version" in dl_server_info()


def make_plugin(path: Path):
    (path / ".codex-plugin").mkdir()
    (path / ".codex-plugin/plugin.json").write_text(json.dumps(
        {"name": "datalens-dev-mcp", "version": "1.1.0", "skills": "./skills/"}))
    (path / "skills/test").mkdir(parents=True)
    (path / "skills/test/SKILL.md").write_text("# Preview")


def test_report_observed_skill_version_and_digest_separately(monkeypatch, tmp_path):
    make_plugin(tmp_path)
    monkeypatch.setattr(identity, "__version__", "1.1.0")
    monkeypatch.setenv("DATALENS_PLUGIN_ROOT", str(tmp_path))
    monkeypatch.setattr(identity, "_ACTIVE_PROVENANCE", {"skills_sha256": identity.content_digest(tmp_path / "skills")})
    assert identity.observed_skills()["skills_match_build"] is True
    (tmp_path / "skills/test/SKILL.md").write_text("# Changed")
    assert identity.observed_skills()["skills_match_build"] is False
    assert identity.observed_skills()["skills_version"] == "1.1.0"
    (tmp_path / ".codex-plugin/plugin.json").write_text('{"name":"other-plugin"}')
    assert identity.observed_skills()["skills_version"] is None
    assert str(tmp_path) not in str(identity.observed_skills())
