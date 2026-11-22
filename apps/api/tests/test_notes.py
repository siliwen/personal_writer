"""「写下的」笔记接口测试。

只挂 ``notes_routes`` 一个路由，不导入 ``app.main``：这条链路与写作业务
（SQLAlchemy / 主库）完全无关，单独测试更快也更能定位问题。
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import notes_store
from app.notes_routes import router

KEY = "unit-test-key"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTES_DB_PATH", str(tmp_path / "notes.db"))
    monkeypatch.setenv("NOTES_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("NOTES_API_KEY", KEY)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


@pytest.fixture()
def no_key_client(tmp_path, monkeypatch):
    monkeypatch.setenv("NOTES_DB_PATH", str(tmp_path / "notes.db"))
    monkeypatch.setenv("NOTES_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.delenv("NOTES_API_KEY", raising=False)
    monkeypatch.setenv("NOTES_API_KEY_FILE", str(tmp_path / "absent.key"))
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _post(client: TestClient, **payload):
    return client.post("/notes", json=payload, headers={"X-API-Key": KEY})


# ---------------------------------------------------------------- 鉴权

def test_read_is_public(client):
    assert client.get("/notes").status_code == 200


def test_write_without_key_is_rejected(client):
    response = client.post("/notes", json={"title": "x"})
    assert response.status_code == 401


def test_write_with_wrong_key_is_rejected(client):
    response = client.post("/notes", json={"title": "x"}, headers={"X-API-Key": "nope"})
    assert response.status_code == 401


def test_write_is_refused_when_key_not_configured(no_key_client):
    """没配密钥时必须拒绝写入，而不是默认放行。"""
    response = no_key_client.post("/notes", json={"title": "x"})
    assert response.status_code == 503


# ---------------------------------------------------------------- 增删改查

def test_create_then_list(client):
    created = _post(client, title="第一条", body="第一段。\n\n第二段。", date="2026-11-22")
    assert created.status_code == 201
    assert created.json()["date"] == "2026-11-22"

    items = client.get("/notes").json()["items"]
    assert [item["title"] for item in items] == ["第一条"]
    # 列表只给"有没有正文"，不给全文（长文列表会很重）
    assert items[0]["has_body"] is True
    assert "body" not in items[0]

    detail = client.get(f"/notes/{items[0]['id']}")
    assert detail.status_code == 200
    assert detail.json()["body"] == "第一段。\n\n第二段。"


def test_detail_of_missing_entry_returns_404(client):
    assert client.get("/notes/4242").status_code == 404


def test_list_is_ordered_by_date_desc(client):
    _post(client, title="九月", date="2026-09-01")
    _post(client, title="十一月", date="2026-11-22")
    _post(client, title="十月", date="2026-10-05")

    titles = [item["title"] for item in client.get("/notes").json()["items"]]
    assert titles == ["十一月", "十月", "九月"]


def test_title_only_entry_has_empty_body(client):
    _post(client, title="只有标题")
    item = client.get("/notes").json()["items"][0]
    assert item["has_body"] is False
    assert client.get(f"/notes/{item['id']}").json()["body"] == ""


# ---------------------------------------------------------------- 配图上传

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c6360000002000100ffff03000006000557bfabd400"
    "00000049454e44ae426082"
)


def test_upload_requires_key(client):
    assert client.post("/notes/media", files={"file": ("a.png", PNG_1PX, "image/png")}).status_code == 401


def test_upload_image_returns_url(client, tmp_path):
    response = client.post(
        "/notes/media",
        files={"file": ("shot.png", PNG_1PX, "image/png")},
        headers={"X-API-Key": KEY},
    )
    assert response.status_code == 201
    url = response.json()["url"]
    assert url.startswith("/media/") and url.endswith(".png")
    saved = tmp_path / "media" / url.rsplit("/", 1)[1]
    assert saved.read_bytes() == PNG_1PX


def test_upload_rejects_non_image(client):
    """把文本改名成 .png 也要拒——类型以文件头为准，不看扩展名和 Content-Type。"""
    response = client.post(
        "/notes/media",
        files={"file": ("evil.png", b"<html><script>alert(1)</script>", "image/png")},
        headers={"X-API-Key": KEY},
    )
    assert response.status_code == 400


def test_upload_rejects_oversized_file(client, monkeypatch):
    monkeypatch.setattr(notes_store, "MAX_IMAGE_BYTES", 16)
    big = PNG_1PX + b"\x00" * 64
    response = client.post(
        "/notes/media",
        files={"file": ("big.png", big, "image/png")},
        headers={"X-API-Key": KEY},
    )
    assert response.status_code == 413


def test_body_accepts_long_text(client):
    long_body = "长文段落。\n\n" * 900  # 约 5400 字，旧上限 6000 之外的新空间
    created = _post(client, title="长文", body=long_body * 2)
    assert created.status_code == 201
    assert len(created.json()["body"]) > 10000


def test_patch_updates_fields(client):
    note_id = _post(client, title="原标题", body="原正文").json()["id"]

    response = client.patch(f"/notes/{note_id}", json={"title": "新标题"}, headers={"X-API-Key": KEY})
    assert response.status_code == 200
    assert response.json()["title"] == "新标题"
    assert response.json()["body"] == "原正文"


def test_delete_removes_entry(client):
    note_id = _post(client, title="要删的").json()["id"]

    assert client.delete(f"/notes/{note_id}", headers={"X-API-Key": KEY}).status_code == 204
    assert client.get("/notes").json()["items"] == []
    assert client.delete(f"/notes/{note_id}", headers={"X-API-Key": KEY}).status_code == 404


def test_patch_missing_entry_returns_404(client):
    response = client.patch("/notes/9999", json={"title": "x"}, headers={"X-API-Key": KEY})
    assert response.status_code == 404


# ---------------------------------------------------------------- 入参校验

def test_empty_title_is_rejected(client):
    assert _post(client, title="   ").status_code == 400


def test_invalid_date_is_rejected(client):
    assert _post(client, title="x", date="2026-13-01").status_code == 400


def test_overlong_title_is_rejected(client):
    assert _post(client, title="字" * 121).status_code == 400


# ---------------------------------------------------------------- 日期归一化

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-11-22", "2026-11-22"),
        ("2026.11.22", "2026-11-22"),
        ("2026/11/22", "2026-11-22"),
        ("2026-11", "2026-11-01"),
        ("2026.9", "2026-09-01"),
    ],
)
def test_normalize_date(raw, expected):
    assert notes_store.normalize_date(raw) == expected


def test_normalize_date_rejects_garbage():
    with pytest.raises(ValueError):
        notes_store.normalize_date("不是日期")
