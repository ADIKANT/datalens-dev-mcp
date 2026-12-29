"""Release checks reject downgrades, occupied tags and divergent artifacts."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'release_version.py'


def source(tmp_path, version='1.1.1', manifest='1.1.1', runtime='1.1.1'):
    (tmp_path / 'pyproject.toml').write_text(f'[project]\nname="datalens-dev-mcp"\nversion="{version}"\n')
    (tmp_path / '.codex-plugin').mkdir()
    (tmp_path / '.codex-plugin/plugin.json').write_text(json.dumps({'version': manifest}))
    (tmp_path / 'src/datalens_dev_mcp').mkdir(parents=True)
    (tmp_path / 'src/datalens_dev_mcp/__init__.py').write_text(f'__version__ = "{runtime}"\n')
    return tmp_path


def run(root, *args):
    return subprocess.run([sys.executable, str(SCRIPT), '--root', str(root), *args], capture_output=True, text=True, check=False)


def test_stable_release_is_newer_than_legacy_and_validation_is_read_only(tmp_path):
    root = source(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    result = run(root, '--previous', '1.1.0+codex.20260910071145', '--tag', 'v1.1.1')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['version'] == '1.1.1'
    assert before == {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}


@pytest.mark.parametrize('version,manifest,runtime,previous,tag', [
    ('1.1.0','1.1.0','1.1.0','1.1.0+codex.20260910071145', 'v1.1.0'),
    ('1.1.1+codex.1','1.1.1+codex.1','1.1.1+codex.1','1.1.0', 'v1.1.1+codex.1'),
    ('1.1.1','1.1.2','1.1.1','1.1.0', 'v1.1.1'),
    ('1.1.1','1.1.1','1.1.0','1.1.0', 'v1.1.1'),
    ('1.1.1','1.1.1','1.1.1','1.1.0', 'v1.1.2'),
])
def test_invalid_release_fails(tmp_path, version, manifest, runtime, previous, tag):
    result = run(source(tmp_path, version, manifest, runtime), '--previous', previous, '--tag', tag)
    assert result.returncode != 0


def test_occupied_tag_cannot_be_reissued(tmp_path):
    root = source(tmp_path)
    result = run(root, '--existing-tag', 'v1.1.1')
    assert result.returncode != 0
    assert 'occupied' in result.stderr


def test_controlled_sync_uses_pyproject_without_changing_it(tmp_path):
    root = source(tmp_path, '1.1.2', '1.1.1', '1.1.1')
    before = (root / 'pyproject.toml').read_bytes()
    result = run(root, '--sync', '--previous', '1.1.1')
    assert result.returncode == 0, result.stderr
    assert (root / 'pyproject.toml').read_bytes() == before
    assert json.loads((root / '.codex-plugin/plugin.json').read_text())['version'] == '1.1.2'
    assert run(root).returncode == 0


def test_git_tag_inventory_and_existing_release_checkout(tmp_path):
    root = source(tmp_path)
    def git(*args):
        return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True)
    git('init')
    git('add', '.')
    git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.invalid', 'commit', '-m', 'fixture')
    git('tag', 'v1.1.1')
    assert run(root, '--check-git').returncode == 1
    assert run(root, '--check-git', '--tag', 'v1.1.1').returncode == 0
    assert run(root, '--check-git', '--allow-tagged-head').returncode == 0
    assert run(root, '--check-git', '--allow-tagged-head', '--sync').returncode == 1
    assert run(root, '--allow-tagged-head', '--sync').returncode == 1
    assert run(root, '--allow-tagged-head').returncode == 1
    git('-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.invalid', 'commit', '--allow-empty', '-m', 'changed')
    assert run(root, '--check-git', '--tag', 'v1.1.1').returncode == 1


def test_archive_audit_checks_version_and_matches_component_order(tmp_path):
    import importlib.util
    import zipfile

    from datalens_dev_mcp.provenance import content_digest

    spec = importlib.util.spec_from_file_location('release_audit', SCRIPT.with_name('check_public_release.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    package = tmp_path / "datalens_dev_mcp"
    for name in (*module.REQUIRED_RUNTIME, "api-note.md", "api/Readme.md"):
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"{}")
    (package / "__init__.py").write_bytes(b'__version__ = "1.1.0"\n')
    stamp = {"format": 1, "package_version": "1.1.0", "package_content_sha256": content_digest(package)}
    (package / "_build_provenance.json").write_text(json.dumps(stamp))
    wheel = tmp_path / 'synthetic.whl'

    def check(version):
        with zipfile.ZipFile(wheel, 'w') as archive:
            for path in package.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(tmp_path))
            archive.writestr(f'datalens_dev_mcp-{version}.dist-info/METADATA', f'Name: datalens-dev-mcp\nVersion: {version}\n')
        module.audit(wheel)

    with pytest.raises(ValueError, match='version'):
        check('1.1.1')
    check('1.1.0')
    (package / "api/Readme.md").write_bytes(b"{x")
    with pytest.raises(ValueError, match="provenance"):
        check('1.1.0')


def test_ci_rejects_legacy_downgrade_without_tags(tmp_path):
    root = source(tmp_path, '1.1.0', '1.1.0', '1.1.0')
    subprocess.run(['git', '-C', str(root), 'init'], check=True, capture_output=True)
    assert run(root, '--check-git').returncode == 1
