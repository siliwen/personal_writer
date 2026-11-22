"""「写下的」条目的 HTTP 层（挂在既有 moxx-api 上）。

对外只有两类接口：
- 读：``GET /notes`` 公开，供 moxx.cn 首页运行时拉取。
- 写：``POST`` / ``PATCH`` / ``DELETE`` 需要 ``X-API-Key`` 头，密钥来自环境变量
  ``NOTES_API_KEY`` 或 ``apps/api/data/.api-key``。**未配置密钥时一律拒绝写入**
  （503），避免一次忘记配置就变成公网可写。

nginx 侧在 moxx.cn 的 server 块里把 ``/api/notes`` 反代到 ``/notes``，
所以首页是同源调用，不需要 CORS。
"""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field

from app import notes_store

router = APIRouter(prefix="/notes", tags=["notes"])


def require_write_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    expected = notes_store.read_api_key()
    if not expected:
        raise HTTPException(status_code=503, detail="写入密钥未配置，已拒绝写入。")
    if not x_api_key or not hmac.compare_digest(x_api_key.strip(), expected):
        raise HTTPException(status_code=401, detail="密钥无效。")


class NoteCreate(BaseModel):
    """长度与日期校验统一交给 notes_store（错误一律 400），这里只做类型声明。

    不用 Pydantic 的 max_length：那会让超长输入返回 422，与空标题/非法日期的
    400 混成两套错误码，调用方（curl / 脚本）要写两套判断。
    """

    title: str = Field(..., description="标题，1–120 字")
    body: str = Field("", description="正文，≤6000 字；为空时首页只显示标题")
    date: str | None = Field(None, description="日期，支持 2026-11-22 / 2026.11.22 / 2026.11；缺省为今天")


class NoteUpdate(BaseModel):
    title: str | None = Field(None, description="标题，1–120 字")
    body: str | None = Field(None, description="正文，≤6000 字")
    date: str | None = None


@router.get("")
def list_notes(response: Response, limit: int = Query(30, ge=1, le=100)) -> dict[str, Any]:
    """公开读取。只返回标题/日期/是否有正文，**不含全文**——长文列表会很重，
    正文由详情接口 ``GET /notes/{id}`` 单独取。"""
    response.headers["Cache-Control"] = "public, max-age=60"
    return {"items": notes_store.list_notes(limit, with_body=False)}


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_write_key)])
def create_note(payload: NoteCreate) -> dict[str, Any]:
    try:
        return notes_store.create_note(payload.title, payload.body, payload.date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/media",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_write_key)],
)
async def upload_media(file: UploadFile = File(...)) -> dict[str, str]:
    """上传一张正文配图，返回可直接写进 body 的 URL。

    只收 PNG / JPEG / WebP / GIF，类型以文件头魔数为准（不信任 Content-Type）。
    """
    # 多个字节是为了区分"刚好 8MB"和"超了"，避免把超大文件整个读进内存
    data = await file.read(notes_store.MAX_IMAGE_BYTES + 1)
    await file.close()
    if len(data) > notes_store.MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="图片过大（上限 8MB）。")
    try:
        return {"url": notes_store.save_media(data)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{note_id}")
def get_note(note_id: int) -> dict[str, Any]:
    """公开读取单条（详情页用）。"""
    item = notes_store.get_note(note_id)
    if item is None:
        raise HTTPException(status_code=404, detail="条目不存在。")
    return item


@router.patch("/{note_id}", dependencies=[Depends(require_write_key)])
def patch_note(note_id: int, payload: NoteUpdate) -> dict[str, Any]:
    try:
        updated = notes_store.update_note(
            note_id, title=payload.title, body=payload.body, date=payload.date
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="条目不存在。")
    return updated


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_write_key)])
def delete_note(note_id: int) -> Response:
    if not notes_store.delete_note(note_id):
        raise HTTPException(status_code=404, detail="条目不存在。")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
