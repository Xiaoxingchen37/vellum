"""设置页的保存类接口（POST）。server.py 按路径转过来，每个函数收请求体、返回要回给页面的 JSON。"""
from __future__ import annotations

from ..chat import chat_models
from ..app import config
from ..engines import engines, openai_api
from ..translate import langs
from ..app.i18n import tr


def save_config(patch: dict) -> dict:
    patch.pop("library_dir", None)
    if "page_cap" in patch and (type(patch["page_cap"]) is not int or patch["page_cap"] < 0):
        raise ValueError(tr("页数确认上限必须是非负整数"))
    if "target" in patch:
        patch["target"] = langs.valid(patch["target"])
    if isinstance(patch.get("openai"), dict):
        patch["openai"] = config.with_key(patch["openai"])
    return {"config": config.public(config.save(patch))}


def save_chat_models(body: dict) -> dict:
    """保存“问 AI”的名单和默认模型；或面板里只改默认。"""
    patch = {}
    if "models" in body:
        patch["models"] = chat_models.sanitize(body["models"])
    if body.get("default"):
        patch["default"] = str(body["default"])
    full = {"chat": patch}
    if isinstance(body.get("keys"), dict):  # 设置里给某家 API 填的 Key，和翻译那边共用
        keys = dict(config.load()["openai"].get("keys") or {})
        keys.update({str(k): str(v).strip() for k, v in body["keys"].items() if v and not str(v).startswith("••••")})
        full["openai"] = {"keys": keys}
    config.save(full)
    return chat_models.listing(config.load())


def test_engine(body: dict) -> dict:
    cfg = config.load()
    if body.get("engine"):
        cfg["engine"] = body["engine"]
    if isinstance(body.get("openai"), dict):
        o = dict(body["openai"])
        key = str(o.get("api_key") or "").strip()
        preset = str(o.get("preset") or "")
        cur_o = cfg.get("openai") or {}
        if not key or key.startswith("••••"):
            url_changed = (preset == "" and o.get("base_url", "").strip().rstrip("/") != cur_o.get("base_url", "").strip().rstrip("/"))
            if not url_changed:
                stored_keys = cur_o.get("keys") or {}
                key = stored_keys.get(preset) or (cur_o.get("api_key") if preset == cur_o.get("preset") else "")
            else:
                key = ""
        o["api_key"] = key
        cfg["openai"] = {**cur_o, **o}
    return engines.test(cfg)


def list_models(body: dict) -> dict:
    """设置页“获取模型列表”：{base_url, preset, api_key}；Key 留空或打码时用这家已存的。"""
    cur_o = config.load().get("openai") or {}
    preset = str(body.get("preset") or "")
    key = str(body.get("api_key") or "").strip()
    if not key or key.startswith("••••"):
        stored_keys = cur_o.get("keys") or {}
        key = stored_keys.get(preset) or (cur_o.get("api_key") if preset == cur_o.get("preset") else "")
    api = body.get("api") or (cur_o.get("api") if preset == cur_o.get("preset") else "")
    try:
        return {"ok": True, "models": openai_api.models({"base_url": body.get("base_url"), "api_key": key, "api": api})}
    except engines.EngineError as e:
        return {"ok": False, "message": str(e)[:300]}


POST = {"/api/config": save_config, "/api/chat/models": save_chat_models,
        "/api/config/test": test_engine, "/api/models/list": list_models}
