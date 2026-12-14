"""LLM 클라이언트 인터페이스와 OpenAI 호환 실제 클라이언트.

설계 원칙:
- 외부 의존성 없이 stdlib(urllib)로 OpenAI 호환 /chat/completions 호출.
- API 키는 환경변수에서만 읽고, 로그/응답에는 절대 노출하지 않는다.
- 실패 시 지수 백오프로 재시도하고, 최종 실패는 명확한 LLMError로 던진다.
- 키가 없으면 StubLLMClient로 자동 폴백해 오프라인에서도 파이프라인이 동작한다.
"""

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional


class LLMError(RuntimeError):
    """LLM 호출 실패를 나타내는 예외 (API 키는 포함하지 않는다)."""


class LLMClient:
    """외부 LLM 클라이언트 프로토콜 (주입 가능 인터페이스)."""

    def generate(self, prompt: str) -> str:
        """프롬프트를 받아 텍스트 응답을 반환한다."""
        raise NotImplementedError("LLMClient.generate must be implemented")

    def name(self) -> str:
        """클라이언트 식별자 (로그/리포트용)."""
        return type(self).__name__


class StubLLMClient(LLMClient):
    """오프라인 기본 클라이언트. 고정된 코드 블록을 반환한다."""

    def generate(self, prompt: str) -> str:
        """스텁 응답을 반환한다."""
        from .code_generator import STUB_MAIN_PY

        return "```python\n" + STUB_MAIN_PY + "```\n"

    def name(self) -> str:
        return "stub"


class OpenAICompatibleClient(LLMClient):
    """OpenAI 호환 Chat Completions API 클라이언트.

    OpenAI, vLLM, Ollama(openai 호환 엔드포인트), Together 등에 그대로 연결된다.
    설정은 생성자 인자 또는 환경변수로 주입한다.

    환경변수:
        LLM_API_KEY / OPENAI_API_KEY : API 키 (필수)
        LLM_BASE_URL : 기본 https://api.openai.com/v1
        LLM_MODEL   : 기본 gpt-4o-mini
        LLM_TIMEOUT : 기본 30(초)
        LLM_RETRIES : 기본 2
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        json_mode: Optional[bool] = None,
        urlopen: Optional[Any] = None,
    ) -> None:
        self.api_key = str(
            api_key
            or os.environ.get("LLM_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
            or ""
        )
        self.base_url = str(
            base_url or os.environ.get("LLM_BASE_URL") or "https://api.openai.com/v1"
        ).rstrip("/")
        self.model = str(model or os.environ.get("LLM_MODEL") or "gpt-4o-mini")
        self.timeout = float(timeout or os.environ.get("LLM_TIMEOUT") or 30)
        self.max_retries = int(max_retries or os.environ.get("LLM_RETRIES") or 2)
        raw_json_mode = json_mode
        if raw_json_mode is None:
            raw_json_mode = str(os.environ.get("LLM_JSON_MODE", "0")).lower() in (
                "1",
                "true",
                "yes",
            )
        self.json_mode = bool(raw_json_mode)
        # 테스트 주입용 (기본은 urllib.request.urlopen)
        self._urlopen = urlopen or urllib.request.urlopen
        if not self.api_key:
            raise LLMError("LLM_API_KEY 또는 OPENAI_API_KEY 환경변수가 필요합니다.")

    def name(self) -> str:
        return f"openai-compatible:{self.model}"

    def generate(self, prompt: str) -> str:
        """단일 사용자 프롬프트로 응답 텍스트를 받는다."""
        return self.chat(
            messages=[
                {"role": "system", "content": self._system_message()},
                {"role": "user", "content": prompt},
            ]
        )

    def chat(self, messages: Any, json_mode: Optional[bool] = None) -> str:
        """메시지 배열로 채팅 완료를 요청하고 content를 반환한다.

        json_mode=True이면 response_format=json_object를 함께 보낸다.
        모델이 이를 지원하지 않아 HTTP 400이 오면 일반 모드로 자동 폴백한다.
        """
        use_json = self.json_mode if json_mode is None else bool(json_mode)
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "timeout": self.timeout,
        }
        if use_json:
            payload["response_format"] = {"type": "json_object"}
        last_error = "unknown error"

        for attempt in range(self.max_retries + 1):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request = urllib.request.Request(
                url=f"{self.base_url}/chat/completions",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
                method="POST",
            )
            try:
                with self._urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8")
                parsed = json.loads(raw)
                content = parsed["choices"][0]["message"]["content"]
                if not isinstance(content, str):
                    raise LLMError("LLM 응답 content가 문자열이 아닙니다.")
                return content
            except urllib.error.HTTPError as exc:
                last_error = self._safe_error(f"HTTP {exc.code}")
                if exc.code == 400 and "response_format" in payload:
                    # 모델이 JSON 모드를 지원하지 않으면 제거하고 다시 시도
                    payload.pop("response_format", None)
                    self.json_mode = False
                    continue
                if exc.code < 500 and exc.code != 429:
                    break  # 인증/요청 오류는 재시도해도 해결되지 않는다
            except Exception as exc:  # 네트워크/파싱 오류
                last_error = self._safe_error(f"{type(exc).__name__}: {exc}")
            if attempt < self.max_retries:
                time.sleep(0.5 * (2 ** attempt))

        raise LLMError(f"LLM 호출 실패 ({self.base_url}): {last_error}")

    def chat_json(self, messages: Any) -> Dict[str, Any]:
        """JSON 모드로 응답을 받아 dict로 파싱한다.

        펜스(```json)로 감싸인 응답도 처리한다. 파싱 실패 시 LLMError.
        """
        content = self.chat(messages, json_mode=True)
        text = content.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            inner = [line for line in lines[1:] if not line.strip().startswith("```")]
            text = "\n".join(inner).strip()
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise LLMError(f"LLM JSON 파싱 실패: {exc}") from exc
        if not isinstance(parsed, dict):
            raise LLMError("LLM JSON 응답이 객체가 아닙니다.")
        return parsed

    @staticmethod
    def _system_message() -> str:
        return (
            "당신은 Windows Python 자동화 코드 생성 전문가입니다. "
            "응답에는 반드시 파일명이 붙은 코드 블록을 포함하세요. "
            "예: ### main.py 다음에 ```python ... ```. "
            "비밀번호 등 자격증명은 하드코딩하지 마세요."
        )

    @staticmethod
    def _safe_error(message: str) -> str:
        """오류 메시지에 API 키 패턴이 섞이면 마스킹한다."""
        result = message
        for env_name in ("LLM_API_KEY", "OPENAI_API_KEY"):
            secret = os.environ.get(env_name) or ""
            if secret and secret in result:
                result = result.replace(secret, "***")
        if "Bearer " in result:
            parts = result.split("Bearer ", 1)
            result = parts[0] + "Bearer ***"
        return result


def create_llm_client(mode: str = "auto", **kwargs: Any) -> LLMClient:
    """모드에 따른 LLM 클라이언트를 생성한다.

    Args:
        mode: "auto" | "stub" | "openai"
            - auto: 키가 있으면 실제 클라이언트, 없으면 스텁
            - stub: 항상 스텁 (오프라인 테스트)
            - openai: 실제 클라이언트 (키 없으면 LLMError)
        **kwargs: OpenAICompatibleClient 생성자 인자.

    Returns:
        LLMClient 인스턴스.
    """
    if mode == "stub":
        return StubLLMClient()
    if mode == "openai":
        return OpenAICompatibleClient(**kwargs)
    if mode == "auto":
        has_key = bool(
            os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        )
        if has_key:
            try:
                return OpenAICompatibleClient(**kwargs)
            except LLMError:
                return StubLLMClient()
        return StubLLMClient()
    raise ValueError(f"알 수 없는 LLM 모드: {mode}")


def llm_status() -> Dict[str, Any]:
    """API 키를 노출하지 않고 현재 LLM 설정 상태만 반환한다."""
    return {
        "api_key_configured": bool(
            os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        ),
        "base_url": os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
        "model": os.environ.get("LLM_MODEL", "gpt-4o-mini"),
        "timeout": os.environ.get("LLM_TIMEOUT", "30"),
        "json_mode": str(os.environ.get("LLM_JSON_MODE", "0")).lower()
        in ("1", "true", "yes"),
    }
