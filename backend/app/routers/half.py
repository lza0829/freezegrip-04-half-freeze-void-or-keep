from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import HALF_TEST_HOOKS
from app.services import half_freeze as hf

router = APIRouter()


class BeginIn(BaseModel):
    session_id: str = ""
    run_id: str = ""
    reason: str = ""


class SessionIn(BaseModel):
    session_id: str = ""
    delay_ms: int = 0


class RecoverIn(BaseModel):
    session_id: str = ""


class SealIn(BaseModel):
    attempt: int | None = None


@router.get("/半截/配置")
def half_config():
    cfg = hf.half_config()
    cfg["test_hooks"] = HALF_TEST_HOOKS
    return cfg


# 字面量路由必须先于 /半截/{token} 注册。
@router.post("/半截/恢复")
def half_recover(body: RecoverIn = RecoverIn()):
    return hf.recover(body.session_id)


@router.get("/半截")
def half_list():
    return hf.list_half()


@router.get("/半截/证据")
def half_evidence():
    return hf.list_evidence()


@router.post("/组/{group_id}/半截开启")
def half_begin(group_id: str, body: BeginIn = BeginIn()):
    try:
        return hf.begin(group_id, body.session_id, body.run_id, body.reason)
    except hf.HalfNotFound as e:
        raise HTTPException(404, str(e)) from e


@router.get("/半截/{token}")
def half_get(token: str, attempt: int | None = None):
    try:
        return hf.get_half(token, attempt)
    except hf.HalfNotFound as e:
        raise HTTPException(404, str(e)) from e


@router.post("/半截/{token}/心跳")
def half_heartbeat(token: str, body: SessionIn = SessionIn()):
    try:
        return hf.heartbeat(token, body.session_id)
    except hf.HalfNotFound as e:
        raise HTTPException(404, str(e)) from e
    except hf.HalfConflict as e:
        raise HTTPException(409, str(e)) from e


@router.post("/半截/{token}/断连")
def half_disconnect(token: str, body: SessionIn = SessionIn()):
    try:
        return hf.disconnect(token, body.session_id, hold_ms=body.delay_ms if HALF_TEST_HOOKS else 0)
    except hf.HalfNotFound as e:
        raise HTTPException(404, str(e)) from e


@router.post("/半截/{token}/提交")
def half_commit(token: str, body: SessionIn = SessionIn()):
    try:
        return hf.commit(token, body.session_id)
    except hf.HalfNotFound as e:
        raise HTTPException(404, str(e)) from e
    except hf.HalfConflict as e:
        raise HTTPException(409, str(e)) from e


@router.post("/半截/{token}/取消")
def half_cancel(token: str):
    try:
        return hf.cancel(token)
    except hf.HalfNotFound as e:
        raise HTTPException(404, str(e)) from e
    except hf.HalfConflict as e:
        raise HTTPException(409, str(e)) from e


@router.post("/半截/{token}/续冻")
def half_seal_commit(token: str, body: SealIn = SealIn()):
    try:
        return hf.seal_commit(token, body.attempt)
    except hf.HalfNotFound as e:
        raise HTTPException(404, str(e)) from e
    except hf.HalfConflict as e:
        raise HTTPException(409, str(e)) from e


@router.post("/半截/{token}/销缝")
def half_seal_void(token: str, body: SealIn = SealIn()):
    try:
        return hf.seal_void(token, body.attempt)
    except hf.HalfNotFound as e:
        raise HTTPException(404, str(e)) from e
    except hf.HalfConflict as e:
        raise HTTPException(409, str(e)) from e
