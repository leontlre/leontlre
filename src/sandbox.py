"""T7: 격리 샌드박스 실행기.

생성 코드를 임시 디렉터리에만 쓰고, 승인 게이트를 통과한 경우에만 실행한다.
기본은 --dry-run이며, 실제 쓰기/전송을 수반하는 실행은 명시적 승인이 필요하다.
OS 수준의 완전 격리(네트워크/파일시스템 차단)는 제공하지 않으므로
민감 데이터가 없는 테스트 데이터에서만 사용한다.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .approval import ApprovalGate, ApprovalRequired, ApprovalStore
from .models import GeneratedCode

SENSITIVE_ENV = (
    "LLM_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "AWS_SECRET_ACCESS_KEY",
)


@dataclass
class SandboxResult:
    status: str = "not_run"  # pass | fail | timeout | error | blocked | not_run
    return_code: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0
    output_hash: str = ""
    files_written: List[str] = field(default_factory=list)
    command: List[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "return_code": self.return_code,
            "stdout": self.stdout[:4000],
            "stderr": self.stderr[:4000],
            "duration_ms": self.duration_ms,
            "output_hash": self.output_hash,
            "files_written": list(self.files_written),
            "command": list(self.command),
            "reason": self.reason,
        }


class SandboxRunner:
    """임시 디렉터리에서 생성 코드를 제한적으로 실행한다."""

    def __init__(
        self,
        timeout_sec: float = 15.0,
        require_approval: bool = True,
        approval_store: Optional[ApprovalStore] = None,
        python_executable: Optional[str] = None,
    ) -> None:
        self.timeout_sec = float(timeout_sec)
        self.require_approval = bool(require_approval)
        self.approval_store = approval_store
        self.python_executable = str(python_executable or sys.executable)
        self._process: Optional[subprocess.Popen] = None

    def status(self) -> Dict[str, Any]:
        return {
            "timeout_sec": self.timeout_sec,
            "require_approval": self.require_approval,
            "approval_configured": self.approval_store is not None,
            "python": self.python_executable,
            "limitation": "OS 수준 네트워크/FS 격리 없음 — 테스트 데이터만 사용",
        }

    def stop(self) -> bool:
        """실행 중인 프로세스를 즉시 종료한다(킬 스위치)."""
        if self._process is None or self._process.poll() is not None:
            return False
        self._process.terminate()
        try:
            self._process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self._process.kill()
        return True

    def run(
        self,
        generated: GeneratedCode,
        code_id: str,
        dry_run: bool = True,
        context: Optional[Dict[str, Any]] = None,
    ) -> SandboxResult:
        """생성 코드를 임시 디렉터리에서 실행한다."""
        if self.require_approval:
            if self.approval_store is None:
                return SandboxResult(status="blocked", reason="승인 저장소가 없습니다.")
            gate = ApprovalGate(self.approval_store)
            ctx = dict(context or {})
            ctx.setdefault("dry_run", bool(dry_run))
            try:
                gate.check(code_id, context=ctx, consume=False)
            except ApprovalRequired as exc:
                return SandboxResult(status="blocked", reason=str(exc))

        result = SandboxResult()
        start = time.time()
        try:
            with tempfile.TemporaryDirectory(prefix="wva_sandbox_") as tmp:
                root = Path(tmp)
                for name, content in (generated.files or {}).items():
                    safe = Path(str(name)).name
                    if not safe:
                        continue
                    target = root / safe
                    target.write_text(str(content), encoding="utf-8")

                command = [
                    self.python_executable,
                    "main.py",
                    "--dry-run" if dry_run else "--approve",
                ]
                result.command = command
                env = dict(os.environ)
                for key in SENSITIVE_ENV:
                    env.pop(key, None)
                env.update(
                    {
                        "SANDBOX": "1",
                        "NO_NETWORK": "1",
                        "PYTHONIOENCODING": "utf-8",
                    }
                )
                self._process = subprocess.Popen(
                    command,
                    cwd=str(root),
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                try:
                    stdout, stderr = self._process.communicate(timeout=self.timeout_sec)
                except subprocess.TimeoutExpired:
                    self.stop()
                    stdout, stderr = self._process.communicate()
                    result.status = "timeout"
                    result.reason = f"실행 시간 {self.timeout_sec}초 초과"
                else:
                    result.status = "pass" if self._process.returncode == 0 else "fail"
                    result.return_code = self._process.returncode

                result.stdout = stdout.decode("utf-8", errors="replace") if stdout else ""
                result.stderr = stderr.decode("utf-8", errors="replace") if stderr else ""
                files = sorted(p.name for p in root.iterdir() if p.is_file())
                result.files_written = files
                digest = hashlib.sha256()
                for name in files:
                    digest.update((root / name).read_bytes())
                result.output_hash = digest.hexdigest()[:24]
        except Exception as exc:
            result.status = "error"
            result.reason = f"{type(exc).__name__}: {exc}"
        finally:
            result.duration_ms = int((time.time() - start) * 1000)
            self._process = None
        return result
