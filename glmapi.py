"""
OpenAI 兼容 API 服务端（单文件示例）
=====================================
基于 FastAPI 实现的 OpenAI 风格 API 服务器，包含：

  - POST /v1/chat/completions   聊天补全（支持流式 SSE 与非流式）
  - GET  /v1/models             模型列表
  - POST /v1/completions        文本补全
  - POST /v1/embeddings         向量嵌入
  - Bearer Token 鉴权
  - CORS 跨域支持

运行方式：
    pip install fastapi uvicorn
    uvicorn openai_api_server:app --host 0.0.0.0 --port 8000
"""

import time
import uuid
from typing import Any, Dict, List, Optional, Union

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

# ============================================================
# 配置
# ============================================================

API_KEYS = {"sk-my-secret-key-123"}      # 允许的 API Key（生产环境改用数据库/环境变量）
SERVED_MODELS = ["demo-model", "demo-model-large"]
DEFAULT_MODEL = "demo-model"


# ============================================================
# 请求模型
# ============================================================

class ChatMessage(BaseModel):
    role: str = "user"
    content: Optional[str] = None


class ChatCompletionRequest(BaseModel):
    model: str = DEFAULT_MODEL
    messages: List[ChatMessage]
    stream: bool = False
    temperature: Optional[float] = 1.0
    top_p: Optional[float] = 1.0
    max_tokens: Optional[int] = None
    n: int = 1
    stop: Optional[Union[str, List[str]]] = None


class CompletionRequest(BaseModel):
    model: str = DEFAULT_MODEL
    prompt: Union[str, List[str]]
    stream: bool = False
    max_tokens: Optional[int] = None
    temperature: Optional[float] = 1.0


class EmbeddingRequest(BaseModel):
    model: str = "text-embedding-demo"
    input: Union[str, List[str]]


# ============================================================
# 工具函数
# ============================================================

def gen_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:24]}"


def count_tokens(text: str) -> int:
    """极简 token 估算（真实场景可用 tiktoken）。"""
    return max(1, len(text) // 2 + 1)


def check_api_key(request: Request) -> str:
    """从请求中解析并校验 Bearer Token。"""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing API key.")
    key = auth[7:].strip()
    if key not in API_KEYS:
        raise HTTPException(status_code=401, detail="Invalid API key.")
    return key


# ============================================================
# “模型”后端 —— 演示用的假模型，
# 实际项目里把 generate_reply() 替换成你自己的推理逻辑即可
# ============================================================

def generate_reply(messages: List[ChatMessage], **kwargs) -> str:
    """非流式：一次性返回完整回复。"""
    last_user = next((m for m in reversed(messages) if m.role == "user"), None)
    user_text = (last_user.content or "") if last_user else ""
    return (
        f"你好！这是来自 [demo-model] 的回复。\n"
        f"你说：\"{user_text}\"\n"
        "提示：把 generate_reply() 替换成真实推理逻辑"
        "（本地大模型 / 上游 OpenAI 兼容接口等），即可对外提供真实服务。"
    )


def stream_reply(messages: List[ChatMessage], **kwargs):
    """流式：逐块 yield 文本片段，模拟打字机效果。"""
    full_text = generate_reply(messages, **kwargs)
    chunk_size = 6
    for i in range(0, len(full_text), chunk_size):
        yield full_text[i: i + chunk_size]
        time.sleep(0.02)


# ============================================================
# OpenAI 风格的响应构造
# ============================================================

def build_chat_response(model: str, content: str, prompt_tokens: int) -> Dict[str, Any]:
    completion_tokens = count_tokens(content)
    return {
        "id": gen_id("chatcmpl"),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def build_chunk(model: str, delta: Dict[str, Any], finish_reason: Optional[str] = None) -> Dict[str, Any]:
    return {
        "id": gen_id("chatcmpl"),
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


# ============================================================
# FastAPI 应用
# ============================================================

app = FastAPI(title="OpenAI-Compatible API Server", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/v1/models")
def list_models(_key: str = Depends(check_api_key)):
    now = int(time.time())
    return {
        "object": "list",
        "data": [
            {"id": m, "object": "model", "created": now, "owned_by": "demo-org"}
            for m in SERVED_MODELS
        ],
    }


@app.post("/v1/chat/completions")
def chat_completions(body: ChatCompletionRequest, _key: str = Depends(check_api_key)):
    if body.model not in SERVED_MODELS:
        return JSONResponse(
            status_code=404,
            content={
                "error": {
                    "message": f"模型 {body.model} 不存在",
                    "type": "invalid_request_error",
                    "code": "model_not_found",
                }
            },
        )

    prompt_tokens = sum(count_tokens(m.content or "") for m in body.messages)

    # ---------------- 流式 SSE ----------------
    if body.stream:
        model = body.model

        def event_stream():
            # 首个 chunk：返回 role
            yield f"data: {build_chunk(model, {'role': 'assistant', 'content': ''})}\n\n"
            for piece in stream_reply(body.messages):
                yield f"data: {build_chunk(model, {'content': piece})}\n\n"
            # 收尾 chunk + [DONE]
            yield f"data: {build_chunk(model, {}, finish_reason='stop')}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    # ---------------- 非流式 ----------------
    content = generate_reply(body.messages)
    return build_chat_response(body.model, content, prompt_tokens)


@app.post("/v1/completions")
def completions(body: CompletionRequest, _key: str = Depends(check_api_key)):
    prompts = [body.prompt] if isinstance(body.prompt, str) else body.prompt
    texts = [generate_reply([ChatMessage(role="user", content=p)]) for p in prompts]
    return {
        "id": gen_id("cmpl"),
        "object": "text_completion",
        "created": int(time.time()),
        "model": body.model,
        "choices": [{"index": i, "text": t, "finish_reason": "stop"} for i, t in enumerate(texts)],
        "usage": {
            "prompt_tokens": sum(count_tokens(p) for p in prompts),
            "completion_tokens": sum(count_tokens(t) for t in texts),
            "total_tokens": 0,
        },
    }


@app.post("/v1/embeddings")
def embeddings(body: EmbeddingRequest, _key: str = Depends(check_api_key)):
    import random

    inputs = [body.input] if isinstance(body.input, str) else body.input
    dim = 8  # 演示用，实际可为 1024/1536 等
    data = [
        {"object": "embedding", "index": i,
         "embedding": [round(random.uniform(-1, 1), 6) for _ in range(dim)]}
        for i, _ in enumerate(inputs)
    ]
    return {
        "object": "list",
        "data": data,
        "model": body.model,
        "usage": {"prompt_tokens": sum(count_tokens(x) for x in inputs), "total_tokens": 0},
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
