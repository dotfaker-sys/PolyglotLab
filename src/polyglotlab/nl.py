"""自然语言入口（第 57 轮）：LLM 只做「自然语言 → 问题 JSON」的翻译。

限制与边界（与证据链纪律一致）：
- **LLM 输出不是证据**：生成的 JSON 必须通过 frontend 契约校验（schema/图规则/
  族区分），之后的一切求解、差分、独立验证都是本机真实执行，证据等级不受 LLM 影响。
- **零新增依赖**：只用标准库 urllib；兼容任何 OpenAI 风格的
  `/chat/completions` 端点（DeepSeek/Qwen/Moonshot/本地 Ollama 等）。
- **密钥只从环境变量读**：不入库、不入日志、不写入任何产物；provenance 只记录
  endpoint host（不含 key）。
- **未配置即明确拒绝**：缺环境变量时 CLI 返回 `LLM_NOT_CONFIGURED`，不伪造。

环境变量：POLYGLOTLAB_LLM_BASE_URL / POLYGLOTLAB_LLM_API_KEY / POLYGLOTLAB_LLM_MODEL
（可选 POLYGLOTLAB_LLM_TIMEOUT_S，默认 120 秒）。
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .contracts import ProblemValidationError, sha256_hex
from .frontend import validate_problem_dict, validate_reachability_dict

ENV_BASE_URL = "POLYGLOTLAB_LLM_BASE_URL"
ENV_API_KEY = "POLYGLOTLAB_LLM_API_KEY"
ENV_MODEL = "POLYGLOTLAB_LLM_MODEL"
ENV_TIMEOUT = "POLYGLOTLAB_LLM_TIMEOUT_S"
DEFAULT_TIMEOUT_S = 120.0

SYSTEM_PROMPT = """你是一个把自然语言问题翻译成 PolyglotLab 问题 JSON 的翻译器。
只输出一个 JSON 对象，不要输出任何解释、前后缀或 Markdown 代码块。

支持两种问题族，字段与规则严格如下：

1) 图着色（graph-coloring，判定模式）：
{"schema_version": "1.0.0", "problem_id": "<非空标识>", "family": "graph-coloring",
 "mode": "decision", "colors": <>=1 的整数>, "nodes": ["<节点名>", ...],
 "edges": [["<节点>", "<节点>"], ...], "seed": 20261207}
规则：nodes 非空且唯一；edges 端点必须出现在 nodes 中；不允许自环（u==v）；
无向图（边的方向无意义，按无序处理）。

2) 关系可达性（reachability，判定模式）：
{"schema_version": "1.0.0", "problem_id": "<非空标识>", "family": "reachability",
 "mode": "decision", "nodes": ["<节点名>", ...],
 "edges": [["<节点>", "<节点>"], ...], "source": "<节点>", "target": "<节点>",
 "seed": 20261207}
规则：nodes 非空且唯一；source/target 必须在 nodes 中；有向图；不允许自环。

通用规则：
- schema_version 固定 "1.0.0"；mode 固定 "decision"；seed 未指定时用 20261207。
- problem_id 用简短英文/数字短横线标识，例如 "triangle-k3"。
- 自然语言未给出颜色数时，图着色默认 colors=3，并在 JSON 中如实采用。
- 用户描述含糊时，选择最小合理解释；不要编造与描述无关的节点或边。
"""

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


class NLClientError(RuntimeError):
    """LLM 不可用、响应畸形或多次尝试仍未产出合法问题 JSON。"""


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str
    model: str
    timeout_s: float = DEFAULT_TIMEOUT_S


@dataclass(frozen=True)
class NLParseResult:
    raw: dict[str, Any]
    family: str
    attempts: int
    prompt_sha256: str
    response_sha256: str
    model: str


def config_from_env(env: Mapping[str, str] | None = None) -> LLMConfig | None:
    e = os.environ if env is None else env
    base = (e.get(ENV_BASE_URL) or "").strip()
    key = (e.get(ENV_API_KEY) or "").strip()
    model = (e.get(ENV_MODEL) or "").strip()
    if not (base and key and model):
        return None
    try:
        timeout = float((e.get(ENV_TIMEOUT) or "").strip() or DEFAULT_TIMEOUT_S)
    except ValueError:
        timeout = DEFAULT_TIMEOUT_S
    return LLMConfig(base_url=base, api_key=key, model=model, timeout_s=timeout)


def endpoint_host(base_url: str) -> str:
    try:
        return urllib.parse.urlsplit(base_url).hostname or "unknown"
    except ValueError:
        return "unknown"


def _http_post_json(url: str, payload: dict[str, Any],
                    headers: dict[str, str], timeout_s: float) -> dict[str, Any]:
    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise NLClientError(f"LLM HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise NLClientError(f"LLM 请求失败: {exc}") from exc
    try:
        obj = json.loads(body)
    except json.JSONDecodeError as exc:
        raise NLClientError(f"LLM 响应不是 JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise NLClientError("LLM 响应顶层不是对象")
    return obj


def chat(cfg: LLMConfig, messages: list[dict[str, str]]) -> str:
    """OpenAI 风格 /chat/completions 调用；temperature 固定 0 追求可复现。"""
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    payload = {"model": cfg.model, "messages": messages, "temperature": 0}
    resp = _http_post_json(
        url, payload,
        {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"},
        cfg.timeout_s)
    try:
        content = resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise NLClientError("LLM 响应缺少 choices[0].message.content") from exc
    if not isinstance(content, str) or not content.strip():
        raise NLClientError("LLM 返回空内容或非字符串")
    return content


def extract_json_object(text: str) -> dict[str, Any]:
    """从模型输出中提取 JSON 对象：容忍代码块围栏与前后说明文字。"""
    candidates: list[str] = []
    m = _FENCE.search(text)
    if m:
        candidates.append(m.group(1).strip())
    candidates.append(text.strip())
    if "{" in text and "}" in text:
        candidates.append(text[text.index("{"): text.rindex("}") + 1])
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    raise NLClientError("LLM 输出中未找到合法 JSON 对象")


def _validate_raw(raw: dict[str, Any]) -> str | None:
    """返回 None 表示通过契约校验；否则返回错误摘要字符串。"""
    family = raw.get("family")
    if family not in ("graph-coloring", "reachability"):
        return f'family 必须为 "graph-coloring" 或 "reachability"，实际为 {family!r}'
    raw_bytes = json.dumps(raw, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8")
    try:
        if family == "reachability":
            validate_reachability_dict(raw, "<natural-language>", raw_bytes)
        else:
            validate_problem_dict(raw, "<natural-language>", raw_bytes)
    except ProblemValidationError as exc:
        detail = "; ".join(str(d.get("message")) for d in exc.diagnostics)
        return f"契约校验失败: {detail}"
    return None


def parse_nl_problem(description: str, cfg: LLMConfig, *, max_attempts: int = 2,
                     chat_fn: Callable[[LLMConfig, list[dict[str, str]]], str] | None = None,
                     ) -> NLParseResult:
    """自然语言 → 合法问题 JSON；失败时带着校验诊断重试。"""
    if max_attempts < 1:
        raise NLClientError("max_attempts 必须 >= 1")
    fn = chat_fn or chat
    messages: list[dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": description},
    ]
    prompt_sha = sha256_hex(json.dumps(messages, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode("utf-8"))
    last_error = ""
    last_resp_sha = ""
    for attempt in range(1, max_attempts + 1):
        content = fn(cfg, messages)
        last_resp_sha = sha256_hex(content.encode("utf-8"))
        raw: dict[str, Any] | None = None
        try:
            raw = extract_json_object(content)
            err: str | None = _validate_raw(raw)
        except NLClientError as exc:
            err = str(exc)
        if err is None and raw is not None:
            return NLParseResult(raw=raw, family=str(raw.get("family")),
                                 attempts=attempt, prompt_sha256=prompt_sha,
                                 response_sha256=last_resp_sha, model=cfg.model)
        last_error = str(err)
        messages = messages + [
            {"role": "assistant", "content": content},
            {"role": "user", "content": f"上一份输出未通过校验：{err}。只输出修正后的 JSON 对象。"},
        ]
    raise NLClientError(f"LLM 在 {max_attempts} 次尝试内未产出合法问题 JSON：{last_error}")
