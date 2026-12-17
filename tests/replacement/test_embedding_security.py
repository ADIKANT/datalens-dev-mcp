"""Disposable keys only. No external recipients, public object changes or live signatures."""

import json
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from private_files import assert_private, permissions
from test_access_bindings import rights, submit

from datalens_dev_mcp.operation_store import OperationStore


def provider(site, metadata_only=False):
    credentials = rights(site, workbooks={"book": {"embed": True, "updateAccessBindings": True, "limitedView": False}})
    entry = {
        **site.sample("getWorkbookEntries")["entries"][0],
        "scope": "dash",
        "type": "",
        "workbookId": "book",
        "entryId": "dash",
        "isLocked": False,
        "mirrored": False,
        "publishedId": "live",
    }
    data = site.sample("listEmbeds")[0]
    bindings = []
    keys = []
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()

    def create_key(body):
        keys.append({**site.sample("getEmbeddingSecret"), **body, "embeddingSecretId": "key"})
        return {"embeddingSecretId": "key", "privateKey": pem}

    def remove_key(body):
        assert keys.pop()["embeddingSecretId"] == body["embeddingSecretId"]
        return body

    def create(body):
        bindings.append({**data, **body, "embedId": "embedded"})
        return bindings[-1]

    def update(body):
        bindings[0].update(body)
        return bindings[0]

    def remove(body):
        assert bindings.pop()["embedId"] == body["embedId"]
        return body

    site.routes.update(
        getWorkbookEntries={"entries": [entry]},
        getEntriesRelations={"relations": []},
        listEmbeds=bindings,
        listEmbeddingSecrets=keys,
        getEmbeddingSecret=lambda _: keys[0],
        createEmbeddingSecret=create_key,
        deleteEmbeddingSecret=remove_key,
        createEmbed=create,
        updateEmbed=update,
        deleteEmbed=remove,
    )
    return bindings, keys, private, credentials


KEY = {"action": "create_secret", "workbook_id": "book", "title": "Private"}
EMBED = {
    "action": "create",
    "entry_id": "dash",
    "workbook_id": "book",
    "title": "Synthetic",
    "secret_id": "key",
    "dependency_ids": [],
    "private_params": ["region"],
    "unsigned_params": [],
    "public_params_mode": False,
}


@pytest.mark.parametrize("edition", ["enterprise", "yacloud"])
@pytest.mark.parametrize("installation", ["3", "2"], indirect=True, ids=["v3", "v2"])
def test_one_time_key_does_not_escape_and_signed_url_is_edition_scoped(installation, tmp_path, edition):
    vault = tmp_path / "private"
    vault.mkdir(mode=0o700)
    permissions(vault, 0o700)
    site = installation(edition, secret_dir=str(vault))
    bindings, keys, private, _ = provider(site)
    key_preview = site.invoke("embed_preview", **KEY)
    assert key_preview["ok"], key_preview
    receipt = submit(site, key_preview, "embed_apply", operation_id="secret")
    assert receipt["readback_verified"] and receipt["key_saved"], receipt
    assert len(list(vault.iterdir())) == 1
    file = next(vault.iterdir())
    assert_private(file)
    assert "PRIVATE KEY" in file.read_text()
    for value in [
        key_preview,
        receipt,
        site.invoke("operation_get", operation_id="secret"),
        site.invoke("embed", action="secret", secret_id="key"),
        site.invoke("embed", action="secrets", workbook_id="book"),
    ]:
        assert "PRIVATE KEY" not in json.dumps(value) and "privateKey" not in json.dumps(value)
    plan = site.invoke("embed_preview", **EMBED)
    assert plan["ok"], plan
    created = submit(site, plan, "embed_apply", operation_id="embed")
    assert created["readback_verified"] and bindings[0]["entryId"] == "dash", created
    review = site.invoke(
        "embed_preview", action="update", workbook_id="book", entry_id="dash", embed_id="embedded", title="Updated"
    )
    assert submit(site, review, "embed_apply")["readback_verified"]
    assert bindings[0]["privateParams"] == ["region"]
    target = {
        "action": "signed",
        "workbook_id": "book",
        "entry_id": "dash",
        "embed_id": "embedded",
        "key_handle": receipt["key_handle"],
    }
    assert not site.invoke("embed_url", **target, params={"other": "invalid"})["ok"]
    assert not site.invoke("embed_url", **target, params={"region": "ok"}, ttl_seconds=36001)["ok"]
    link = site.invoke("embed_url", **target, params={"region": ["one"]}, ttl_seconds=300)
    assert link["ok"] and "dl_embed_token=" not in json.dumps(link), link
    path = Path(link["artifact_path"])
    assert_private(path)
    base, token = path.read_text().split("#dl_embed_token=")
    assert base == ("https://datalens.ru" if edition == "yacloud" else site.config.base_url) + "/embeds/dash"
    claims = jwt.decode(token, private.public_key(), algorithms=["PS256"])
    assert claims["exp"] - claims["iat"] == 300
    assert claims["params"] == {"region": ["one"]} and claims["embedId"] == "embedded"
    assert (
        claims["dlEmbedService"]
        == ("YC" if edition == "yacloud" else "ENTERPRISE") + "_DATALENS_EMBEDDING_SERVICE_MARK"
    )
    path.unlink()
    for entry in OperationStore().root.glob("*.json"):
        assert token not in entry.read_text() and "PRIVATE KEY" not in entry.read_text()
    delete = {"action": "delete_secret", "workbook_id": "book", "secret_id": "key"}
    assert not site.invoke("embed_preview", **delete)["ok"]
    for params in [{"action": "delete", "workbook_id": "book", "entry_id": "dash", "embed_id": "embedded"}, delete]:
        remove = site.invoke("embed_preview", **params)
        assert not submit(site, remove, "embed_apply")["ok"]
        removed = submit(site, remove, "embed_apply", confirmed_delete=remove["confirmed_delete"])
        assert removed["readback_verified"], removed
    assert not keys and not bindings


def test_refuse_missing_unsafe_or_foreign_key_storage_before_creation(installation, tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    permissions(folder, 0o755)
    for value in ("", str(folder), str(folder / "absent")):
        site = installation(secret_dir=value)
        provider(site)
        assert not site.invoke("embed_preview", **KEY)["ok"]
        assert not any(m.startswith("create") for m, p in site.calls)
    permissions(folder, 0o700)
    owner = installation(secret_dir=str(folder))
    provider(owner)
    receipt = submit(owner, owner.invoke("embed_preview", **KEY), "embed_apply")
    other = installation("enterprise", secret_dir=str(folder))
    provider(other)
    assert not other.invoke(
        "embed_url",
        action="signed",
        workbook_id="book",
        entry_id="dash",
        embed_id="embedded",
        key_handle=receipt["key_handle"],
        params={"region": "example"},
    )["ok"]
    assert not other.calls


def test_corporate_and_public_embedding_are_separate_and_never_grant_access(installation):
    site = installation("enterprise")
    provider(site)
    response = site.invoke("embed_url", action="corporate", entry_id="dash", workbook_id="book")
    assert response["url"] == site.config.base_url + "/preview/dash?_embedded=1" and response["requires_session"]
    assert not site.invoke("embed_url", action="public", entry_id="dash", workbook_id="book")["ok"]
    assert not any(m.startswith(("create", "update")) for m, _ in site.calls)
