"""Atomic Splash Studio — local FastAPI + SQLite proxy for Atomic Chat / Splash.

No network service is exposed publicly: launch.py binds to 127.0.0.1.
The API credential lives in the macOS Keychain if keyring is available, never
in HTTP responses, frontend state, SQLite or exported transcripts.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import time
import uuid
from functools import lru_cache
from contextlib import contextmanager
from pathlib import Path
from typing import Any, AsyncIterator
from urllib.parse import urlsplit

import bleach
import httpx
import mistune
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("SPLASH_STUDIO_DATA", str(ROOT / "data"))).expanduser().resolve()
WEB = ROOT / "web"
DB_PATH = DATA / "studio.sqlite3"
CONFIG_PATH = DATA / "config.json"
DEFAULT_URL = "http://127.0.0.1:1337/v1"
SERVICE_NAME = "Atomic Splash Studio / Local API"
KEY_ACCOUNT = "local-atomic-chat"
ALLOWED_ORIGINS = {"http://127.0.0.1:8765", "http://localhost:8765"}
# Additional origins only when explicitly using a secure reverse proxy.
ALLOWED_ORIGINS.update(x.strip() for x in os.environ.get("SPLASH_STUDIO_ALLOWED_ORIGINS", "").split(",") if x.strip())
DATA.mkdir(parents=True, exist_ok=True)
with contextlib.suppress(OSError): DATA.chmod(0o700)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def uid() -> str:
    return str(uuid.uuid4())


def safe_url(value: str) -> str:
    parts = urlsplit(value.strip().rstrip("/"))
    if (parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parts.username or parts.password or parts.query or parts.fragment or not parts.port):
        raise ValueError("Utilise uniquement une API HTTP locale (127.0.0.1 ou localhost).")
    path = parts.path.rstrip("/")
    if path and path != "/v1":
        raise ValueError("L'URL de l'API doit se terminer par /v1.")
    return f"http://{parts.netloc}/v1"


def config_default() -> dict:
    return {
        "api_url": DEFAULT_URL,
        "default_model": "",
        "theme": "system",
        "temperature": .3,
        "top_p": .8,
        "top_k": 20,
        "min_p": .05,
        "repeat_penalty": 1.05,
        "frequency_penalty": 0,
        "presence_penalty": 0,
        "effort": "high",
        "thinking_budget": 4096,
        "max_tokens": 16000,
        "stream": True,
    }


def read_config() -> dict:
    cfg = config_default()
    if CONFIG_PATH.exists():
        try:
            raw = json.loads(CONFIG_PATH.read_text("utf-8"))
            cfg.update({k:v for k,v in raw.items() if k in cfg})
        except (ValueError, OSError):
            pass
    return cfg


def save_config(cfg: dict) -> None:
    temp = CONFIG_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps({k:v for k,v in cfg.items() if k in config_default()}, ensure_ascii=False, indent=2), "utf-8")
    with contextlib.suppress(OSError): temp.chmod(0o600)
    temp.replace(CONFIG_PATH)


# Attempt Keychain first. Without a Keychain, keep the secret only in this process.
_session_key = ""
try:
    import keyring
except ImportError:
    keyring = None


def get_key() -> str:
    if os.environ.get("ATOMIC_CHAT_API_KEY"):
        return os.environ["ATOMIC_CHAT_API_KEY"]
    if os.environ.get("SPLASH_API_KEY"):
        return os.environ["SPLASH_API_KEY"]
    if _session_key:
        return _session_key
    if keyring is not None:
        with contextlib.suppress(Exception):
            return keyring.get_password(SERVICE_NAME, KEY_ACCOUNT) or ""
    return ""


def set_key(value: str) -> bool:
    """Returns True if Keychain persisted the token, False for session-only."""
    global _session_key
    _session_key = value
    if keyring is not None:
        try:
            if value:
                keyring.set_password(SERVICE_NAME, KEY_ACCOUNT, value)
            else:
                with contextlib.suppress(Exception):
                    keyring.delete_password(SERVICE_NAME, KEY_ACCOUNT)
            return True
        except Exception:
            pass
    return False


@contextmanager
def connect():
    c = sqlite3.connect(DB_PATH, timeout=8)
    try:
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=8000")
        with c:
            yield c
    finally:
        c.close()


def init_db() -> None:
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS chats (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',
          pinned INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS chats_sort ON chats (archived, pinned DESC, updated_at DESC);
        CREATE TABLE IF NOT EXISTS messages (
          id TEXT PRIMARY KEY,
          chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
          role TEXT NOT NULL CHECK(role IN ('user','assistant','system')),
          content TEXT NOT NULL DEFAULT '', reasoning TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL DEFAULT 'done', model TEXT NOT NULL DEFAULT '',
          finish_reason TEXT, error TEXT, usage_json TEXT NOT NULL DEFAULT '{}',
          metrics_json TEXT NOT NULL DEFAULT '{}', params_json TEXT NOT NULL DEFAULT '{}',
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS msg_chat_sort ON messages(chat_id, created_at, rowid);
        CREATE TABLE IF NOT EXISTS presets (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, settings_json TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        """.replace("CREATE INDEX IF NOT EXISTS msg_chat_sort ON messages(chat_id, created_at, rowid);",
                      "CREATE INDEX IF NOT EXISTS msg_chat_sort ON messages(chat_id, created_at);"))
        # Interrupted streams after an application crash are still visible.
        db.execute("UPDATE messages SET status='interrupted' WHERE status='streaming'")


init_db()


def row_chat(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in row.keys()}


def row_msg(row: sqlite3.Row, render: bool = True) -> dict:
    d = {k: row[k] for k in row.keys() if not k.endswith("_json")}
    for key in ("usage", "metrics", "params"):
        try:
            d[key] = json.loads(row[key + "_json"])
        except (ValueError, TypeError):
            d[key] = {}
    if render and d["role"] == "assistant" and d["status"] != "streaming":
        d["html"] = markdown_html(d["content"])
    return d


# Render Markdown with escaping and a strict HTML allowlist; never render model HTML.
class SafeRenderer(mistune.HTMLRenderer):
    def block_code(self, code: str, info: str | None = None) -> str:
        lang = (info or "").strip().split()[0].lower() if info else ""
        lang = re.sub(r"[^a-z0-9_+#.-]", "", lang)[:35]
        if lang in {"py"}: lang = "python"
        if lang in {"js"}: lang = "javascript"
        if lang in {"ts"}: lang = "typescript"
        cls = f' class="language-{lang}"' if lang else ""
        return f'<pre><code{cls}>{mistune.escape(code)}</code></pre>\n'


md_engine = mistune.create_markdown(
    renderer=SafeRenderer(escape=True), plugins=["table", "strikethrough", "task_lists", "url", "math"]
)
TAGS = list(bleach.sanitizer.ALLOWED_TAGS) + [
    "p","pre","code","hr","h1","h2","h3","h4","h5","h6","table","thead","tbody",
    "tr","th","td","span","div","input","del","sup","sub","details","summary","br",
]
ATTRS = {"a":["href","title","rel"], "code":["class"], "span":["class"],
         "th":["align"], "td":["align"], "input":["type","checked","disabled"]}


@lru_cache(maxsize=256)
def markdown_html(source: str) -> str:
    if not source: return ""
    html = md_engine(source[:650000])
    return bleach.clean(html, tags=TAGS, attributes=ATTRS, protocols=["http","https","mailto"], strip=True)


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Protect write endpoints from drive-by cross-site requests.
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and origin not in ALLOWED_ORIGINS:
                return JSONResponse({"detail": "Origine non autorisée."}, status_code=403)
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Requête externe refusée."}, status_code=403)
        return await call_next(request)


app = FastAPI(title="Atomic Splash Studio", docs_url=None, redoc_url=None)
app.add_middleware(LocalOnlyMiddleware)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


@app.get("/")
async def index():
    return FileResponse(WEB / "index.html", media_type="text/html", headers={"Cache-Control":"no-cache"})


@app.get("/app.css")
async def css():
    return FileResponse(WEB / "app.css", media_type="text/css")


@app.get("/app.js")
async def js():
    return FileResponse(WEB / "app.js", media_type="text/javascript")


@app.get("/favicon.svg")
async def favicon():
    return FileResponse(WEB / "favicon.svg", media_type="image/svg+xml")


@app.get("/api/health")
async def health():
    return {"ok": True, "version": "1.0.0", "database": True, "key_available": bool(get_key())}


@app.get("/api/settings")
async def settings():
    return {"settings": read_config(), "has_key": bool(get_key()),
            "key_store": "keychain" if keyring is not None else "session", "data_dir": str(DATA)}


class SettingsUpdate(BaseModel):
    settings: dict[str, Any] = Field(default_factory=dict)
    api_key: str | None = None


PARAM_RANGES = {
    "temperature": (0, 2), "top_p": (0, 1), "top_k": (0, 200), "min_p": (0, 1),
    "frequency_penalty": (-2, 2), "presence_penalty": (-2, 2), "repeat_penalty": (0, 2),
    "thinking_budget": (0, 65536), "max_tokens": (128, 65536),
}
LEVELS = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}


def validate_settings(input_cfg: dict[str, Any], base: dict | None = None) -> dict:
    cfg = dict(base or read_config())
    for k, v in input_cfg.items():
        if k not in config_default(): continue
        if k in PARAM_RANGES:
            lo, hi = PARAM_RANGES[k]
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
                raise HTTPException(422, f"Valeur invalide pour {k} ({lo}–{hi}).")
            cfg[k] = int(v) if k in {"top_k", "thinking_budget", "max_tokens"} else float(v)
        elif k == "api_url":
            try: cfg[k] = safe_url(str(v))
            except ValueError as exc: raise HTTPException(422, str(exc)) from exc
        elif k == "effort":
            if v not in LEVELS: raise HTTPException(422, "Niveau de réflexion invalide.")
            cfg[k] = v
        elif k == "theme":
            if v not in {"light","dark","system"}: raise HTTPException(422, "Thème invalide.")
            cfg[k] = v
        elif k == "stream":
            cfg[k] = bool(v)
        elif k == "default_model":
            cfg[k] = str(v)[:512]
    return cfg


@app.put("/api/settings")
async def update_settings(body: SettingsUpdate):
    cfg = validate_settings(body.settings)
    save_config(cfg)
    persisted = None
    if body.api_key is not None:
        if len(body.api_key) > 1024: raise HTTPException(422, "Clé API trop longue.")
        persisted = set_key(body.api_key.strip())
    return {"settings": cfg, "has_key": bool(get_key()), "persisted_key": persisted}


async def upstream(method: str, path: str, payload: dict | None = None, timeout: float = 25.0) -> dict:
    cfg = read_config()
    headers = {"Accept":"application/json"}
    if get_key(): headers["Authorization"] = f"Bearer {get_key()}"
    async with httpx.AsyncClient(trust_env=False, timeout=timeout) as client:
        try:
            result = await client.request(method, cfg["api_url"] + path, headers=headers, json=payload)
            result.raise_for_status()
            return result.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                raise HTTPException(401, "Clé API refusée. Vérifie la clé dans Paramètres → Connexion.") from exc
            raise HTTPException(502, f"API locale : HTTP {exc.response.status_code}.") from exc
        except (httpx.RequestError, ValueError) as exc:
            raise HTTPException(503, f"API locale indisponible sur {cfg['api_url']}. Vérifie le serveur Atomic Chat.") from exc


@app.get("/api/models")
async def models():
    try:
        raw = await upstream("GET", "/models")
        data = raw.get("data", []) if isinstance(raw, dict) else []
        return {"connected": True, "models": [
            {"id": m.get("id", ""), "owned_by": m.get("owned_by", "")}
            for m in data if isinstance(m, dict) and m.get("id")
        ], "api_url": read_config()["api_url"]}
    except HTTPException as exc:
        return {"connected": False, "models": [], "error": exc.detail, "api_url": read_config()["api_url"]}


@app.get("/api/chats")
async def chats(search: str = "", archived: bool = False, limit: int = 150):
    limit = min(300,max(1,limit))
    with connect() as db:
        query = "SELECT chats.*, (SELECT count(*) FROM messages WHERE chat_id=chats.id) AS message_count FROM chats WHERE archived=?"
        values: list[Any] = [int(archived)]
        if search.strip():
            query += " AND (title LIKE ? OR EXISTS (SELECT 1 FROM messages WHERE messages.chat_id=chats.id AND (content LIKE ? OR reasoning LIKE ?)))"
            s = "%" + search.strip()[:120] + "%"
            values.extend((s,s,s))
        query += " ORDER BY pinned DESC, updated_at DESC LIMIT ?"
        values.append(limit)
        return [row_chat(row) for row in db.execute(query, values)]


class ChatCreate(BaseModel):
    title: str = "Nouvelle conversation"
    model: str = ""


@app.post("/api/chats")
async def new_chat(body: ChatCreate):
    id = uid()
    cfg = read_config()
    stamp = now()
    title = body.title.strip()[:110] or "Nouvelle conversation"
    model = body.model or cfg["default_model"]
    with connect() as db:
        db.execute("INSERT INTO chats(id,title,model,created_at,updated_at) VALUES (?,?,?,?,?)",
                   (id,title,model,stamp,stamp))
    return {"id":id,"title":title,"model":model,"pinned":0,"archived":0,"created_at":stamp,"updated_at":stamp}


def get_chat_or_404(id: str) -> dict:
    with connect() as db:
        row = db.execute("SELECT * FROM chats WHERE id=?", (id,)).fetchone()
    if not row: raise HTTPException(404,"Conversation introuvable.")
    return row_chat(row)


@app.get("/api/chats/{chat_id}")
async def get_chat(chat_id: str, before: str = "", limit: int = 100):
    chat = get_chat_or_404(chat_id)
    limit = min(150, max(1,limit))
    with connect() as db:
        params: list[Any] = [chat_id]
        sql = "SELECT * FROM messages WHERE chat_id=?"
        if before:
            sql += " AND created_at < (SELECT created_at FROM messages WHERE id=? AND chat_id=?)"
            params.extend((before,chat_id))
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit + 1)
        rows = db.execute(sql, params).fetchall()
    more = len(rows)>limit
    rows = rows[:limit]
    return {"chat":chat,"messages":[row_msg(r) for r in reversed(rows)],"has_more":more}


class ChatPatch(BaseModel):
    title: str | None = None
    pinned: bool | None = None
    archived: bool | None = None
    model: str | None = None


@app.patch("/api/chats/{chat_id}")
async def patch_chat(chat_id: str, body: ChatPatch):
    get_chat_or_404(chat_id)
    change = body.model_dump(exclude_none=True)
    if not change: return get_chat_or_404(chat_id)
    if "title" in change: change["title"] = str(change["title"]).strip()[:110] or "Sans titre"
    if "model" in change: change["model"] = str(change["model"])[:512]
    for k in {"pinned", "archived"} & change.keys(): change[k] = int(change[k])
    change["updated_at"] = now()
    fields = ", ".join(f"{key}=?" for key in change)
    with connect() as db:
        db.execute(f"UPDATE chats SET {fields} WHERE id=?", [*change.values(),chat_id])
    return get_chat_or_404(chat_id)


active: dict[str,asyncio.Event] = {}


@app.delete("/api/chats/{chat_id}")
async def remove_chat(chat_id: str):
    if chat_id in active: raise HTTPException(409,"Arrête la génération avant de supprimer la conversation.")
    with connect() as db:
        count = db.execute("DELETE FROM chats WHERE id=?", (chat_id,)).rowcount
    if not count: raise HTTPException(404,"Conversation introuvable.")
    return {"deleted":True}


@app.post("/api/chats/{chat_id}/stop")
async def stop(chat_id: str):
    event = active.get(chat_id)
    if event: event.set()
    return {"requested": bool(event)}


class MsgRequest(BaseModel):
    content: str = Field(min_length=1, max_length=120000)
    model: str = ""
    params: dict[str,Any] = Field(default_factory=dict)
    regenerate: bool = False


def sse_data(obj: dict) -> list[tuple[str,str]]:
    result=[]
    # Unified OpenAI chat-completions shape.
    if isinstance(obj.get("usage"), dict): result.append(("usage",obj["usage"]))
    if isinstance(obj.get("timings"), dict): result.append(("timings",obj["timings"]))
    for c in obj.get("choices",[]) if isinstance(obj.get("choices"),list) else []:
        if not isinstance(c, dict): continue
        d = c.get("delta") or c.get("message") or {}
        if isinstance(d,dict):
            for k in ("reasoning_content","reasoning","thinking"):
                if d.get(k):
                    val=d[k]
                    if isinstance(val,dict): val=val.get("text","")
                    if isinstance(val,str): result.append(("reasoning",val))
            content=d.get("content","")
            if isinstance(content,str) and content: result.append(("content",content))
            elif isinstance(content,list):
                for part in content:
                    if isinstance(part,dict) and part.get("text"): result.append(("content",str(part["text"])))
        if c.get("finish_reason") is not None: result.append(("finish",str(c["finish_reason"])))
    if obj.get("error"):
        e=obj["error"]
        result.append(("error",str(e.get("message",e) if isinstance(e,dict) else e)))
    return result


def nd(event: str, data: Any) -> bytes:
    return (json.dumps({"type":event,"data":data},ensure_ascii=False,separators=(",",":")) + "\n").encode("utf-8")


def update_message(id: str, answer: str, reasoning: str, status: str, *, metrics: dict | None=None,
                   usage: dict | None=None, finish: str | None=None, error: str | None=None) -> None:
    with connect() as db:
        db.execute("""UPDATE messages SET content=?,reasoning=?,status=?,usage_json=?,metrics_json=?,finish_reason=?,error=?,updated_at=? WHERE id=?""",
                  (answer,reasoning,status,json.dumps(usage or {}),json.dumps(metrics or {}),finish,error,now(),id))


def prepare_payload(params: dict, model: str, history: list[dict]) -> dict:
    p = validate_settings(params)
    # Settings are saved in the UI for all generation options. The API can ignore
    # Splash-specific fields when forwarding via Atomic Chat's OpenAI proxy.
    return {
        "model": model,
        "messages": history,
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": p["temperature"], "top_p":p["top_p"], "top_k":p["top_k"],
        "min_p":p["min_p"], "repetition_penalty":p["repeat_penalty"],
        "frequency_penalty":p["frequency_penalty"], "presence_penalty":p["presence_penalty"],
        "max_tokens":p["max_tokens"], "reasoning_effort":p["effort"],
        **({"thinking_token_budget":p["thinking_budget"]} if p["effort"] not in ("none","minimal") else {}),
    }


@app.post("/api/chats/{chat_id}/generate")
async def generate(chat_id: str, req: MsgRequest, request: Request):
    chat = get_chat_or_404(chat_id)
    if chat_id in active: raise HTTPException(409,"Une génération est déjà en cours dans cette conversation.")
    if chat["archived"]: raise HTTPException(409,"Désarchive cette conversation pour écrire.")
    user_content=req.content.strip()
    if not user_content: raise HTTPException(422,"Le message est vide.")
    model = (req.model or chat["model"] or read_config()["default_model"]).strip()
    if not model: raise HTTPException(422,"Sélectionne un modèle dans les paramètres.")
    opts = validate_settings(req.params)
    with connect() as db:
        history_rows=db.execute("SELECT role,content FROM messages WHERE chat_id=? AND status != 'error' ORDER BY created_at,id",(chat_id,)).fetchall()
        history=[{"role":r["role"],"content":r["content"]} for r in history_rows if r["content"].strip()]
        # Last N turns to keep requests bounded; the full chat remains in SQLite.
        history=history[-60:]
        stamp=now()
        user_id,asst_id=uid(),uid()
        db.execute("INSERT INTO messages(id,chat_id,role,content,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                   (user_id,chat_id,"user",user_content,"done",stamp,stamp))
        db.execute("""INSERT INTO messages(id,chat_id,role,content,reasoning,status,model,params_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                   (asst_id,chat_id,"assistant","","","streaming",model,json.dumps(opts),now(),now()))
        if chat["title"] == "Nouvelle conversation":
            name=re.sub(r"\s+"," ",user_content).strip()[:65]
            db.execute("UPDATE chats SET title=?,model=?,updated_at=? WHERE id=?", (name,model,now(),chat_id))
        else:
            db.execute("UPDATE chats SET model=?,updated_at=? WHERE id=?", (model,now(),chat_id))
    history.append({"role":"user","content":user_content})
    payload=prepare_payload(opts,model,history)
    event=asyncio.Event()
    active[chat_id]=event
    base=read_config()["api_url"]
    headers={"Accept":"text/event-stream", "Content-Type":"application/json"}
    if get_key(): headers["Authorization"] = f"Bearer {get_key()}"

    async def iterator() -> AsyncIterator[bytes]:
        start=time.monotonic()
        first=None; first_answer=None; finish=None; usage:dict={}; timings:dict={}; error=None
        thoughts:list[str]=[]; answer:list[str]=[]; chunks=0; last_save=0.0
        status="interrupted"
        yield nd("start",{"user_id":user_id,"assistant_id":asst_id,"model":model})
        try:
            timeout=httpx.Timeout(connect=12,read=None,write=18,pool=10)
            async with httpx.AsyncClient(timeout=timeout,trust_env=False) as client:
                async with client.stream("POST",base+"/chat/completions",headers=headers,json=payload) as res:
                    if res.status_code >= 400:
                        msg=(await res.aread())[:350].decode("utf-8","replace")
                        raise RuntimeError("Clé API refusée (401)." if res.status_code == 401 else
                                           f"API locale HTTP {res.status_code} : {msg}")
                    lines:list[str]=[]
                    async for line in res.aiter_lines():
                        if event.is_set() or await request.is_disconnected():
                            status="interrupted"
                            break
                        line=line.rstrip("\r")
                        if line.startswith("data:"):
                            lines.append(line[5:].lstrip(" "))
                            continue
                        if line and not line.startswith(("event:",":","id:","retry:")):
                            # Support uncommon NDJSON streams as well.
                            lines.append(line)
                        if not line and lines:
                            raw="\n".join(lines); lines.clear()
                            if raw == "[DONE]":
                                status="done"
                                break
                            try: obj=json.loads(raw)
                            except ValueError: continue
                            if not isinstance(obj,dict): continue
                            for kind,value in sse_data(obj):
                                if kind == "usage":
                                    usage=value if isinstance(value,dict) else {}
                                    continue
                                if kind == "timings":
                                    timings=value if isinstance(value,dict) else {}
                                    continue
                                if kind == "finish":
                                    finish=value
                                    continue
                                if kind == "error": raise RuntimeError(value)
                                chunks+=1
                                at=time.monotonic()
                                if first is None: first=at
                                if kind=="content":
                                    answer.append(value)
                                    if first_answer is None: first_answer=at
                                else: thoughts.append(value)
                                yield nd("delta",{"kind":kind,"text":value})
                                if at-last_save>0.85:
                                    update_message(asst_id,"".join(answer),"".join(thoughts),"streaming")
                                    last_save=at
                        if time.monotonic()-last_save>2:
                            await asyncio.sleep(0)
                    else:
                        status="done" if not event.is_set() else "interrupted"
                    # SSE streams may omit a final blank delimiter.
                    if lines and not event.is_set():
                        with contextlib.suppress(ValueError):
                            obj=json.loads("\n".join(lines))
                            for kind,value in sse_data(obj):
                                if kind=="usage": usage=value
                                elif kind=="timings": timings=value
                                elif kind=="finish": finish=value
                                elif kind in {"content","reasoning"}:
                                    (answer if kind=="content" else thoughts).append(value)
                                    yield nd("delta",{"kind":kind,"text":value})
                    if not event.is_set() and status != "done": status="done"
        except asyncio.CancelledError:
            status="interrupted"
            raise
        except (httpx.RequestError,RuntimeError, ValueError) as exc:
            status="error"
            error=str(exc).replace(get_key(),"[secret]") if get_key() else str(exc)
            yield nd("error",{"message":error})
        finally:
            elapsed=round(time.monotonic()-start,3)
            approx=round((sum(map(len,thoughts))+sum(map(len,answer)))/3.8)
            tokens=usage.get("completion_tokens")
            reported_speed=timings.get("predicted_per_second")
            actual_speed=round(reported_speed,2) if isinstance(reported_speed,(int,float)) and reported_speed>0 else (round(tokens/max(time.monotonic()-(first or start),.001),2) if isinstance(tokens,int) else None)
            metrics={"elapsed_seconds":elapsed,"ttft_seconds":round(first-start,3) if first is not None else None,
                     "first_answer_seconds":round(first_answer-start,3) if first_answer is not None else None,
                     "completion_tokens":tokens,"prompt_tokens":usage.get("prompt_tokens"),
                     "timings":timings,
                     "reasoning_tokens":(usage.get("completion_tokens_details") or {}).get("reasoning_tokens") if isinstance(usage.get("completion_tokens_details"),dict) else None,
                     "approx_total_tokens":approx,"tokens_per_second":actual_speed,
                     "estimated_tokens_per_second":round(approx/max(elapsed,.001),2),"chunks":chunks,
                     "has_answer":bool("".join(answer).strip()),"note":"Les estimations en tokens ne remplacent pas les comptes de l'API."}
            update_message(asst_id,"".join(answer),"".join(thoughts),status,metrics=metrics,usage=usage,finish=finish,error=error)
            active.pop(chat_id,None)
            # Yield completion if client is still connected; disconnects need no event.
            if not await request.is_disconnected():
                yield nd("done",{"assistant_id":asst_id,"status":status,"finish_reason":finish,
                                 "usage":usage,"metrics":metrics,"html":markdown_html("".join(answer)),"error":error})

    return StreamingResponse(iterator(),media_type="application/x-ndjson",headers={
        "Cache-Control":"no-cache, no-store", "X-Accel-Buffering":"no", "X-Content-Type-Options":"nosniff"})


class MarkdownRequest(BaseModel):
    content: str = Field(max_length=650000)


@app.post("/api/render")
async def render(body: MarkdownRequest):
    return {"html":markdown_html(body.content)}


@app.get("/api/chats/{chat_id}/export")
async def export_chat(chat_id: str, format: str = "md"):
    chat = get_chat_or_404(chat_id)
    with connect() as db:
        rows=db.execute("SELECT * FROM messages WHERE chat_id=? ORDER BY created_at,id",(chat_id,)).fetchall()
    msgs=[row_msg(r,False) for r in rows]
    slug=re.sub(r"[^a-zA-Z0-9_-]+","-",chat["title"]).strip("-")[:36] or "conversation"
    if format=="json":
        content=json.dumps({"chat":chat,"messages":msgs},ensure_ascii=False,indent=2)
        return Response(content,media_type="application/json",headers={"Content-Disposition":f'attachment; filename="{slug}.json"'})
    if format!="md": raise HTTPException(422,"Format disponible : md ou json.")
    lines=[f'# {chat["title"]}\n']
    for msg in msgs:
        lines += [f'\n## {"Utilisateur" if msg["role"]=="user" else "Assistant"}\n',msg["content"]]
        if msg["reasoning"]: lines += ["\n<details><summary>Réflexion</summary>\n\n",msg["reasoning"],"\n</details>\n"]
    return Response("\n".join(lines),media_type="text/markdown; charset=utf-8",headers={"Content-Disposition":f'attachment; filename="{slug}.md"'})


@app.get("/api/backup")
async def backup():
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".sqlite3",delete=False) as temp:
        name=temp.name
    try:
        dest=sqlite3.connect(name)
        try:
            with connect() as src:
                src.backup(dest)
        finally:
            dest.close()
        data=Path(name).read_bytes()
    finally:
        with contextlib.suppress(FileNotFoundError):os.unlink(name)
    return Response(data,media_type="application/x-sqlite3",headers={"Content-Disposition":"attachment; filename=atomic-splash-studio.sqlite3"})


@app.get("/api/presets")
async def get_presets():
    with connect() as db:
        rows=db.execute("SELECT * FROM presets ORDER BY created_at DESC").fetchall()
    return [{"id":r["id"],"name":r["name"],"settings":json.loads(r["settings_json"])} for r in rows]


class PresetRequest(BaseModel):
    name: str = Field(min_length=1,max_length=64)
    settings: dict[str, Any]


@app.post("/api/presets")
async def create_preset(body: PresetRequest):
    validated=validate_settings(body.settings)
    pid=uid()
    with connect() as db:
        db.execute("INSERT INTO presets VALUES (?,?,?,?)",(pid,body.name.strip(),json.dumps(validated),now()))
    return {"id":pid,"name":body.name.strip(),"settings":validated}


@app.delete("/api/presets/{preset_id}")
async def delete_preset(preset_id: str):
    with connect() as db: db.execute("DELETE FROM presets WHERE id=?",(preset_id,))
    return {"deleted":True}


@app.post("/api/import-cli")
async def import_cli():
    """Copy CLI runs into chats, read-only to source. No arbitrary paths."""
    sources=[ROOT.parent / "test_atomic_splash" / "resultats_splash",
             ROOT.parent / "resultats_splash"]
    imported=0
    for folder in sources:
        if not folder.is_dir():continue
        for run in folder.iterdir():
            if not run.is_dir() or not (run / "metrics.json").exists():continue
            try:
                metrics=json.loads((run/"metrics.json").read_text("utf-8"))
                answer=(run/"answer.md").read_text("utf-8") if (run/"answer.md").exists() else ""
                thinking=(run/"reasoning.txt").read_text("utf-8") if (run/"reasoning.txt").exists() else ""
                prompt=(run/"prompt.txt").read_text("utf-8") if (run/"prompt.txt").exists() else ""
            except (ValueError,OSError): continue
            chat_id=str(uuid.uuid5(uuid.NAMESPACE_URL,str(run.resolve())))
            stamp=metrics.get("when") or now()
            if not isinstance(stamp,str):stamp=now()
            model=str(metrics.get("model", ""))
            with connect() as db:
                if db.execute("SELECT 1 FROM chats WHERE id=?",(chat_id,)).fetchone():continue
                db.execute("INSERT INTO chats(id,title,model,created_at,updated_at) VALUES (?,?,?,?,?)",
                           (chat_id,f"CLI · {run.name}"[:110],model,stamp,stamp))
                db.execute("INSERT INTO messages(id,chat_id,role,content,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                           (uid(),chat_id,"user",prompt or "Benchmark CLI importé",stamp,stamp))
                db.execute("""INSERT INTO messages(id,chat_id,role,content,reasoning,status,model,finish_reason,metrics_json,created_at,updated_at)
                              VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                           (uid(),chat_id,"assistant",answer,thinking,"done",model,metrics.get("finish_reason"),json.dumps(metrics),stamp,stamp))
            imported+=1
    return {"imported":imported}
