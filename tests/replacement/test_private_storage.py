"""Native file security, rollback and integrity, including Windows ACLs and reparse points."""
import hashlib
import os
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from private_files import assert_private, link, permissions

from datalens_dev_mcp.api import vault
from datalens_dev_mcp.api.errors import DataLensSafetyError, InputContractError
from datalens_dev_mcp.api.private import create_private, read_private


def test_private_file_is_exclusive_bounded_and_owner_only(tmp_path):
    path = tmp_path / "Файл.bin"
    body = b"\x00\x1a\r\n\xff"
    with os.fdopen(create_private(path), "wb") as output:
        output.write(body)
    assert_private(path)
    assert read_private(path, limit=len(body), sha256=hashlib.sha256(body).hexdigest()) == body
    with pytest.raises(FileExistsError):
        create_private(path)
    for opts in [{"limit": 1}, {"limit": 5, "sha256": "0" * 64}]:
        with pytest.raises(InputContractError):
            read_private(path, **opts)
    alias = tmp_path / "alias"
    link(alias, path)
    with pytest.raises(InputContractError):
        read_private(alias, limit=5)
    alias.unlink()
    permissions(path, 0o644)
    with pytest.raises(InputContractError) as exc:
        read_private(path, limit=5)
    assert path.name not in str(exc.value)


def test_vault_rejects_shared_directory_and_discards_only_unused_reservation(tmp_path):
    path = tmp_path / "vault"
    path.mkdir()
    runtime = SimpleNamespace(config=SimpleNamespace(secret_dir=str(path), scope_id=lambda: "one"))
    permissions(path, 0o755)
    with pytest.raises(DataLensSafetyError), vault.reserve(runtime):
        pytest.fail("Shared storage was accepted")
    permissions(path, 0o700)
    with vault.reserve(runtime):
        assert len(list(path.iterdir())) == 1
    assert not list(path.iterdir())
    with vault.reserve(runtime) as store:
        handle = store("secret", "book", "synthetic")
    assert_private(next(path.iterdir()))
    assert vault.load_key(runtime, handle, "book") == ("secret", "synthetic")


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions and alternate data streams")
def test_windows_rejects_ancestor_junction_and_alternate_stream(tmp_path):
    path = tmp_path / "actual"
    path.mkdir()
    alias = tmp_path / "alias"
    link(alias, path)
    with pytest.raises(PermissionError):
        create_private(alias / "rejected")
    with pytest.raises(PermissionError):
        create_private(path / "rejected:stream")
    assert not list(path.iterdir())


def test_zoneinfo_available():
    assert ZoneInfo("Europe/Moscow").key == "Europe/Moscow"
