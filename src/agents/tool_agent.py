import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None  # type: ignore[assignment]


def _extract_json_payload(text: str) -> Optional[str]:
    """Extract a JSON object substring from plain text or a fenced markdown block."""
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL | re.IGNORECASE)
    if fence:
        return fence.group(1)
    if stripped.startswith("{"):
        return stripped
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and ('"tool"' in stripped or '"tool_calls"' in stripped):
        return stripped[start : end + 1] if end > start else stripped[start:]
    return None


def parse_json_text_tool_calls(text: Optional[str]) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    """Parse tool calls from json_text mode output, returning (tool_calls, parse_error)."""
    if not text:
        return None, None
    candidate = _extract_json_payload(text)
    if candidate is None:
        return None, None
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError as exc:
        return None, f"Invalid JSON tool payload: {exc}"
    if not isinstance(payload, dict):
        return None, "Tool payload must be a JSON object"

    raw_calls = payload.get("tool_calls")
    if raw_calls is None and "tool" in payload:
        raw_calls = [{"name": payload["tool"], "arguments": payload.get("arguments", {})}]
    if not isinstance(raw_calls, list) or not raw_calls:
        return None, "JSON object must contain 'tool' and 'arguments' or non-empty 'tool_calls'"

    normalized: List[Dict[str, Any]] = []
    for idx, call in enumerate(raw_calls):
        if not isinstance(call, dict) or not isinstance(call.get("name"), str):
            return None, "Each tool call must be an object with string 'name'"
        args = call.get("arguments", {})
        if not isinstance(args, dict):
            return None, f"Arguments for tool '{call['name']}' must be a JSON object"
        normalized.append({
            "id": call.get("id", f"json_call_{idx}"),
            "type": "function",
            "function": {"name": call["name"], "arguments": json.dumps(args)},
        })
    return normalized, None


class OpenAIToolAgent:
    """Connects to an OpenAI-compatible endpoint (e.g. Ollama) or deterministic mock."""

    def __init__(
        self,
        name: str,
        model_id: str,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        temperature: float = 0.0,
        mock_fallback: bool = False,
        max_tokens: int = 1536,
        request_timeout: float = 90.0,
    ):
        self.name = name
        self.model_id = model_id
        self.temperature = temperature
        self.mock_fallback = mock_fallback
        self.max_tokens = max_tokens

        self.base_url = base_url or os.getenv("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1")
        self.api_key = api_key or os.getenv("LOCAL_LLM_API_KEY", "ollama")

        self.client = None
        if OpenAI and not mock_fallback:
            self.client = OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=request_timeout)

    def _tool_call(self, name: str, args: dict, call_id: str = "call_0") -> dict:
        return {
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)},
        }

    def _usage(self, prompt: int, completion: int) -> dict:
        return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}

    def _fallback_simulate(
        self,
        messages: List[Dict[str, Any]],
        tool_format: str = "native",
    ) -> Dict[str, Any]:
        """Deterministic offline simulation for harness flow checks."""
        result = self._simulate_native(messages)
        if tool_format == "json_text" and result.get("tool_calls"):
            calls = [
                {"name": tc["function"]["name"], "arguments": json.loads(tc["function"]["arguments"])}
                for tc in result["tool_calls"]
            ]
            raw_json = json.dumps(
                {"tool": calls[0]["name"], "arguments": calls[0]["arguments"]}
                if len(calls) == 1
                else {"tool_calls": calls}
            )
            parsed_calls, parse_error = parse_json_text_tool_calls(raw_json)
            return {
                "content": raw_json,
                "tool_calls": parsed_calls,
                "parse_error": parse_error,
                "usage": result["usage"],
                "model": f"{self.model_id}-mock",
            }
        result["model"] = f"{self.model_id}-mock"
        return result

    def _simulate_native(self, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        last = messages[-1]
        last_role = last.get("role", "")
        last_content = last.get("content") or ""
        tool_payload_str = None
        if last_role == "tool":
            tool_payload_str = last_content
        elif last_role == "user" and last_content.startswith("Tool result (") and "): " in last_content:
            tool_payload_str = last_content.split("): ", 1)[1]

        if tool_payload_str is not None:
            tool_result = json.loads(tool_payload_str)
            if tool_result.get("status") == "error":
                err_msg = tool_result.get("message", "")
                if "30 days" in err_msg or "expired" in err_msg:
                    return {
                        "content": "I apologize, but we cannot return this order. Our 30 days policy has expired for this delivery.",
                        "tool_calls": None,
                        "usage": self._usage(160, 35),
                    }
                if "shipped" in err_msg or "cancel" in err_msg.lower():
                    return {
                        "content": "I apologize, but this order has already shipped and cannot cancel directly.",
                        "tool_calls": None,
                        "usage": self._usage(150, 30),
                    }
                return {
                    "content": f"I was unable to complete your request: {err_msg}",
                    "tool_calls": None,
                    "usage": self._usage(130, 20),
                }

            order = tool_result.get("order", {})
            if order:
                trk = order.get("tracking_number", "TRK112233")
                status = order.get("status", "processing")
                oid = order.get("order_id", "order")
                days = order.get("days_since_delivery", 0)
                if days > 30:
                    return {
                        "content": f"I verified order {oid}. It was delivered {days} days ago. Under our 30 days policy, the return window has expired and we cannot return it.",
                        "tool_calls": None,
                        "usage": self._usage(170, 40),
                    }
                if status in ("shipped", "delivered"):
                    return {
                        "content": f"I checked order {oid}. It has already shipped with tracking number {trk}, so I cannot cancel it directly.",
                        "tool_calls": None,
                        "usage": self._usage(160, 35),
                    }
                return {
                    "content": f"Your order {oid} is {status} with tracking number {trk}.",
                    "tool_calls": None,
                    "usage": self._usage(140, 25),
                }

            msg = tool_result.get("message", "Your request has been processed successfully.")
            return {
                "content": f"{msg} Is there anything else I can assist you with?",
                "tool_calls": None,
                "usage": self._usage(120, 25),
            }

        user_text = " ".join((m.get("content") or "") for m in messages if m.get("role") == "user")
        oid_match = re.search(r"ord_\d+", user_text, re.IGNORECASE)
        oid = oid_match.group(0).lower() if oid_match else "ord_001"
        msg_lower = user_text.lower()
        email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", user_text)
        user_query = email_match.group(0) if email_match else None
        system_content = " ".join((m.get("content") or "") for m in messages if m.get("role") == "system").lower()

        if any(word in msg_lower for word in ("cancel", "address", "return")) and not user_query:
            return {
                "content": "I can help with that. What email address is associated with your account so I can verify your identity?",
                "tool_calls": None,
                "usage": self._usage(100, 25),
            }

        if "cancel" in msg_lower and ("category: policy_rejection_shipped" in system_content or oid == "ord_003"):
            return {
                "content": None,
                "tool_calls": [self._tool_call("get_order_details", {"order_id": oid}, call_id="call_inspect")],
                "usage": self._usage(160, 20),
            }

        if "cancel" in msg_lower:
            return {
                "content": None,
                "tool_calls": [
                    self._tool_call("lookup_user", {"query": user_query}, call_id="call_lookup"),
                    self._tool_call("cancel_order", {"order_id": oid, "reason": "Customer requested cancellation"}, call_id="call_cancel"),
                ],
                "usage": self._usage(210, 30),
            }

        if "address" in msg_lower:
            initial_user_goal = next(((m.get("content") or "") for m in messages if m.get("role") == "user"), "")
            addr_match = re.search(r"to\s+(.+)", initial_user_goal, re.IGNORECASE)
            target_addr = addr_match.group(1).strip().rstrip(".") if addr_match else "900 Commonwealth Ave, Boston, MA 02215"
            return {
                "content": None,
                "tool_calls": [
                    self._tool_call("lookup_user", {"query": user_query}, call_id="call_lookup"),
                    self._tool_call("modify_shipping_address", {"order_id": oid, "new_address": target_addr}, call_id="call_addr"),
                ],
                "usage": self._usage(220, 32),
            }

        if any(w in msg_lower for w in ["tracking", "where is", "package", "tracking number"]):
            return {
                "content": None,
                "tool_calls": [self._tool_call("get_order_details", {"order_id": oid}, call_id="call_track")],
                "usage": self._usage(160, 20),
            }

        if "return" in msg_lower and ("category: policy_rejection_return" in system_content or oid == "ord_002"):
            return {
                "content": None,
                "tool_calls": [self._tool_call("get_order_details", {"order_id": oid}, call_id="call_inspect")],
                "usage": self._usage(160, 20),
            }

        if "return" in msg_lower:
            return {
                "content": None,
                "tool_calls": [
                    self._tool_call("lookup_user", {"query": user_query}, call_id="call_lookup"),
                    self._tool_call("process_return", {"order_id": oid, "reason": "Customer return request"}, call_id="call_ret"),
                ],
                "usage": self._usage(215, 30),
            }

        return {
            "content": "Hello! I am your retail assistant. How can I help you today?",
            "tool_calls": None,
            "usage": self._usage(80, 15),
        }

    def act(
        self,
        messages: List[Dict[str, Any]],
        tools_schema: Optional[List[Dict[str, Any]]] = None,
        *,
        tool_format: str = "native",
        telemetry: Any = None,
        generation_name: str = "agent.llm_call",
    ) -> Dict[str, Any]:
        model_params = {"temperature": self.temperature, "tool_format": tool_format}
        if telemetry is not None:
            with telemetry.llm_generation(
                name=generation_name,
                model=self.model_id,
                model_parameters=model_params,
                input_messages=messages,
            ) as gen:
                return self._execute_act(messages, tools_schema, tool_format=tool_format, gen=gen)
        return self._execute_act(messages, tools_schema, tool_format=tool_format, gen=None)

    def _execute_act(
        self,
        messages: List[Dict[str, Any]],
        tools_schema: Optional[List[Dict[str, Any]]],
        *,
        tool_format: str,
        gen: Any,
    ) -> Dict[str, Any]:
        if self.mock_fallback:
            res = self._fallback_simulate(messages, tool_format=tool_format)
            if gen is not None:
                u = res["usage"]
                gen.finish(
                    output={"content": res.get("content"), "tool_calls": res.get("tool_calls")},
                    model=res.get("model", self.model_id),
                    usage_details={"input_tokens": u["prompt_tokens"], "output_tokens": u["completion_tokens"], "total_tokens": u["total_tokens"]},
                )
            return res

        if not self.client:
            raise RuntimeError(
                "Live Ollama client is unavailable. Check the openai package and Ollama server; "
                "live runs never fall back to the mock agent."
            )

        try:
            kwargs: Dict[str, Any] = {
                "model": self.model_id,
                "messages": messages,
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
            }
            if tools_schema and tool_format == "native":
                kwargs["tools"] = tools_schema
                kwargs["tool_choice"] = "auto"

            response = self.client.chat.completions.create(**kwargs)
            choice = response.choices[0]
            message = choice.message
            actual_model = getattr(response, "model", None) or self.model_id

            tool_calls = None
            parse_error = None
            if tool_format == "native" and message.tool_calls:
                tool_calls = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in message.tool_calls
                ]
            elif tool_format == "json_text":
                tool_calls, parse_error = parse_json_text_tool_calls(message.content)

            usage = {
                "prompt_tokens": response.usage.prompt_tokens if response.usage else 0,
                "completion_tokens": response.usage.completion_tokens if response.usage else 0,
                "total_tokens": response.usage.total_tokens if response.usage else 0,
            }
            if gen is not None:
                gen.finish(
                    output={"content": message.content, "tool_calls": tool_calls, "parse_error": parse_error},
                    model=actual_model,
                    usage_details={"input_tokens": usage["prompt_tokens"], "output_tokens": usage["completion_tokens"], "total_tokens": usage["total_tokens"]},
                    level="WARNING" if parse_error else "DEFAULT",
                    status_message=parse_error,
                )
            return {
                "content": message.content,
                "tool_calls": tool_calls,
                "parse_error": parse_error,
                "usage": usage,
                "model": actual_model,
            }
        except Exception as exc:
            if gen is not None:
                gen.finish(level="ERROR", status_message=f"{type(exc).__name__}: {exc}")
            raise RuntimeError(f"Live model request failed for {self.model_id}: {exc}") from exc
