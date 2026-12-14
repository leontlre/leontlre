"""T5: 승인 게이트 + 로컬 웹 승인 UI.

이중 게이트(LLM 전송 / 코드 실행) 중 **코드 실행 승인**을 담당한다.
승인 없이는 `ApprovalGate.check()`가 예외를 던진다.
승인 범위는 1회(once) / 조건부(conditional) / 영구(permanent) 3종이다.
"""

import difflib
import hashlib
import html
import json
import time
import urllib.parse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

RISK_PATTERNS: Dict[str, Tuple[str, ...]] = {
    "파일 삭제": ("shutil.rmtree", "os.remove", "os.unlink"),
    "외부 전송": ("requests.post", "urlopen(", "smtplib", "socket."),
    "프로세스 실행": ("subprocess", "os.system", "Popen("),
    "민감 경로": ("Desktop", "Documents", "C:\\Users", "C:/Users"),
    "자격증명 하드코딩": ("password=", "api_key=", "token="),
}
SCOPES = ("once", "conditional", "permanent")


class ApprovalRequired(RuntimeError):
    """승인되지 않은 코드를 실행하려 할 때 발생한다."""


@dataclass
class ApprovalRequest:
    code_id: str
    project_id: str = ""
    files: Dict[str, str] = field(default_factory=dict)
    spec: Dict[str, Any] = field(default_factory=dict)
    diff_text: str = ""
    risk_flags: List[str] = field(default_factory=list)
    test_passed: Optional[bool] = None
    created_at: int = field(default_factory=lambda: int(time.time() * 1000))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code_id": self.code_id,
            "project_id": self.project_id,
            "files": dict(self.files),
            "spec": dict(self.spec),
            "diff_text": self.diff_text,
            "risk_flags": list(self.risk_flags),
            "test_passed": self.test_passed,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ApprovalRequest":
        return cls(
            code_id=str(d.get("code_id", "")),
            project_id=str(d.get("project_id", "")),
            files=dict(d.get("files") or {}),
            spec=dict(d.get("spec") or {}),
            diff_text=str(d.get("diff_text") or ""),
            risk_flags=list(d.get("risk_flags") or []),
            test_passed=d.get("test_passed"),
            created_at=int(d.get("created_at") or 0),
        )


@dataclass
class ApprovalDecision:
    code_id: str
    scope: str
    approved: bool
    decided_by: str = "user"
    reason: str = ""
    conditions: Dict[str, Any] = field(default_factory=dict)
    decided_at: int = field(default_factory=lambda: int(time.time() * 1000))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code_id": self.code_id,
            "scope": self.scope,
            "approved": self.approved,
            "decided_by": self.decided_by,
            "reason": self.reason,
            "conditions": dict(self.conditions),
            "decided_at": self.decided_at,
        }


class ApprovalStore:
    """결정/소비 이력을 JSONL append-only로 보관한다."""

    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _entries(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        entries: List[Dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
        return entries

    def _append(self, entry: Dict[str, Any]) -> None:
        entry.setdefault("decided_at", int(time.time() * 1000))
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def decide(
        self,
        code_id: str,
        scope: str,
        approved: bool = True,
        decided_by: str = "user",
        reason: str = "",
        conditions: Optional[Dict[str, Any]] = None,
    ) -> ApprovalDecision:
        if scope not in SCOPES:
            raise ValueError(f"알 수 없는 승인 범위: {scope}")
        decision = ApprovalDecision(
            code_id=code_id,
            scope=scope,
            approved=bool(approved),
            decided_by=decided_by,
            reason=reason,
            conditions=dict(conditions or {}),
        )
        self._append(decision.to_dict())
        return decision

    def latest(self, code_id: str) -> Optional[Dict[str, Any]]:
        matches = [e for e in self._entries() if e.get("code_id") == code_id]
        return matches[-1] if matches else None

    def history(self, code_id: str) -> List[Dict[str, Any]]:
        return [e for e in self._entries() if e.get("code_id") == code_id]

    def is_approved(
        self,
        code_id: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> bool:
        allowed, _ = self.check(code_id, context=context, consume=False)
        return allowed

    def check(
        self,
        code_id: str,
        context: Optional[Dict[str, Any]] = None,
        consume: bool = True,
    ) -> Tuple[bool, str]:
        """승인 여부를 확인한다. once는 1회 소비하면 이후 거부된다."""
        entry = self.latest(code_id)
        if entry is None:
            return False, "승인 이력이 없습니다."
        if entry.get("decision") == "consumed":
            return False, "1회 승인이 이미 사용되었습니다."
        if not entry.get("approved"):
            return False, f"거부되었습니다: {entry.get('reason', '')}"

        scope = entry.get("scope")
        if scope == "permanent":
            return True, "영구 승인"
        if scope == "once":
            if consume:
                self._append(
                    {"code_id": code_id, "decision": "consumed", "reason": "1회 사용"}
                )
            return True, "1회 승인"
        if scope == "conditional":
            conditions = entry.get("conditions") or {}
            ctx = context or {}
            for key, expected in conditions.items():
                if ctx.get(key) != expected:
                    return False, f"조건 불일치: {key}"
            return True, "조건부 승인"
        return False, f"알 수 없는 범위: {scope}"


class ApprovalGate:
    """생성 코드 실행 전 호출하는 게이트."""

    def __init__(self, store: ApprovalStore) -> None:
        self.store = store

    def check(
        self,
        code_id: str,
        context: Optional[Dict[str, Any]] = None,
        consume: bool = True,
    ) -> Tuple[bool, str]:
        """승인되지 않았으면 ApprovalRequired를 던진다."""
        allowed, reason = self.store.check(
            code_id, context=context, consume=consume
        )
        if not allowed:
            raise ApprovalRequired(f"코드 {code_id} 실행 승인 필요: {reason}")
        return True, reason


def code_id_for_files(files: Dict[str, str]) -> str:
    """파일 트리의 내용 해시를 코드 ID로 사용한다(변경 시 무효화)."""
    payload = json.dumps(files, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def scan_risks(files: Dict[str, str]) -> List[str]:
    """생성 코드에서 되돌리기 어려운 작업 패턴을 찾는다."""
    combined = "\n".join(str(v) for k, v in files.items() if k.endswith(".py"))
    lowered = combined.lower()
    flags: List[str] = []
    for label, patterns in RISK_PATTERNS.items():
        if any(str(p).lower() in lowered for p in patterns):
            flags.append(label)
    return flags


def build_request(out_dir: str) -> ApprovalRequest:
    """파이프라인 산출물로 승인 요청을 만든다."""
    base = Path(out_dir)
    gen_dir = base / "generated"
    files: Dict[str, str] = {}
    if gen_dir.exists():
        for path in sorted(gen_dir.iterdir()):
            if path.is_file():
                files[path.name] = path.read_text(encoding="utf-8")

    spec: Dict[str, Any] = {}
    spec_path = base / "spec.yaml"
    if spec_path.exists():
        try:
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
        except ValueError:
            spec = {}

    report: Dict[str, Any] = {}
    report_path = base / "test_report.json"
    if report_path.exists():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except ValueError:
            report = {}

    code_id = code_id_for_files(files)
    versions_dir = base / "approvals" / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    previous_path = versions_dir / f"{code_id}.json"
    latest_path = base / "approvals" / "latest.json"
    previous: Dict[str, str] = {}
    if latest_path.exists():
        try:
            previous = json.loads(latest_path.read_text(encoding="utf-8"))
        except ValueError:
            previous = {}
    version_json = json.dumps(files, ensure_ascii=False, indent=2)
    previous_path.write_text(version_json, encoding="utf-8")
    latest_path.write_text(version_json, encoding="utf-8")

    diff_text = "신규 생성 코드 (이전 버전 없음)"
    if previous:
        diff_lines: List[str] = []
        for name in sorted(set(files) | set(previous)):
            old = (previous.get(name) or "").splitlines(keepends=True)
            new = (files.get(name) or "").splitlines(keepends=True)
            chunk = list(
                difflib.unified_diff(old, new, fromfile=f"a/{name}", tofile=f"b/{name}")
            )
            diff_lines.extend(chunk)
        diff_text = "".join(diff_lines) or "변경 없음"

    request = ApprovalRequest(
        code_id=code_id,
        project_id=str(spec.get("spec_id", "")),
        files=files,
        spec=spec,
        diff_text=diff_text[:8000],
        risk_flags=scan_risks(files),
        test_passed=report.get("passed"),
    )
    requests_dir = base / "approvals" / "requests"
    requests_dir.mkdir(parents=True, exist_ok=True)
    request_path = requests_dir / f"{code_id}.json"
    request_path.write_text(
        json.dumps(request.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return request


def load_requests(out_dir: str) -> List[ApprovalRequest]:
    requests_dir = Path(out_dir) / "approvals" / "requests"
    if not requests_dir.exists():
        return []
    result: List[ApprovalRequest] = []
    for path in sorted(requests_dir.glob("*.json")):
        try:
            result.append(ApprovalRequest.from_dict(json.loads(path.read_text(encoding="utf-8"))))
        except (ValueError, OSError):
            continue
    return result


def render_preview_html(request: ApprovalRequest, decision: Optional[Dict[str, Any]]) -> str:
    """승인 화면 HTML (외부 리소스 없음, 모든 값 escape)."""
    status = "미결정"
    if decision:
        status = "승인" if decision.get("approved") else "거부"
        status += f" ({decision.get('scope', '')})"
    risks = "".join(
        f"<li class='risk'>{html.escape(str(flag))}</li>" for flag in request.risk_flags
    ) or "<li>위험 패턴 없음</li>"
    scope_options = "".join(
        f'<option value="{s}">{s}</option>' for s in SCOPES
    )
    diff = html.escape(request.diff_text)
    return f"""
<section class="request">
  <h2>코드 {html.escape(request.code_id)} <small>{html.escape(status)}</small></h2>
  <p>파일: {html.escape(', '.join(sorted(request.files)))} / 정적검사: {html.escape(str(request.test_passed))}</p>
  <h3>위험 요소</h3><ul>{risks}</ul>
  <h3>변경 내용 (diff)</h3><pre class="diff">{diff}</pre>
  <form method="post" action="/decide">
    <input type="hidden" name="code_id" value="{html.escape(request.code_id)}">
    <label>승인 범위 <select name="scope">{scope_options}</select></label>
    <label>의견 <input name="reason" placeholder="선택"></label>
    <button type="submit" name="decision" value="approve">승인</button>
    <button type="submit" name="decision" value="reject">거부</button>
  </form>
</section>
"""


def render_page(requests: List[ApprovalRequest], store: ApprovalStore) -> str:
    sections = "".join(
        render_preview_html(req, store.latest(req.code_id)) for req in requests
    ) or "<p>승인 대기 요청이 없습니다.</p>"
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<title>WORKFLOW VISION AI — 승인 센터</title>
<style>
body{{font-family:system-ui,sans-serif;margin:2rem;background:#f7f8fa;color:#222}}
.request{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:1.2rem;margin-bottom:1.5rem}}
.diff{{background:#111;color:#eee;padding:1rem;overflow:auto;max-height:320px;font-size:12px}}
.risk{{color:#a00}} small{{color:#666}} label{{display:block;margin:.5rem 0}}
button{{padding:.5rem 1rem;margin-right:.5rem}}
</style></head><body><h1>승인 센터</h1>
<p>승인 전에는 코드가 실행되지 않습니다. 1회 승인은 1회 실행 후 소모됩니다.</p>
{sections}</body></html>"""


def make_handler(store: ApprovalStore) -> type:
    """ApprovalStore를 바인딩한 RequestHandler 클래스를 만든다."""

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: str, content_type: str = "text/html; charset=utf-8") -> None:
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/api/pending"):
                payload = [
                    {
                        "code_id": r.code_id,
                        "risk_flags": r.risk_flags,
                        "decision": store.latest(r.code_id),
                    }
                    for r in load_requests(str(store.path.parent.parent))
                ]
                self._send(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    "application/json; charset=utf-8",
                )
                return
            out_dir = str(store.path.parent.parent)
            self._send(render_page(load_requests(out_dir), store))

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            fields = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
            code_id = (fields.get("code_id") or [""])[0]
            scope = (fields.get("scope") or ["once"])[0]
            reason = (fields.get("reason") or [""])[0]
            approved = (fields.get("decision") or ["reject"])[0] == "approve"
            if code_id:
                store.decide(code_id, scope, approved, reason=reason)
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

        def log_message(self, fmt: str, *args: Any) -> None:
            pass

    return Handler


class ApprovalServer:
    """로컬호스트 전용 승인 서버."""

    def __init__(self, store: ApprovalStore, port: int = 8765) -> None:
        self.store = store
        self.port = int(port)
        self.server: Optional[ThreadingHTTPServer] = None

    def serve_forever(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.store))
        print(f"승인 센터: http://127.0.0.1:{self.port}/")
        self.server.serve_forever()

    def shutdown(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
