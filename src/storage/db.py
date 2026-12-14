"""T6: SQLite 저장 계층 (docs/02_MVP기술설계.md §4 DDL 구현).

13개 테이블 + append-only 감사 로그(체인 해시). SQLCipher 대신 로컬 파일이며,
파일 권한과 전송 승인은 상위 계층(T5)에서 처리한다.
"""

import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

DDL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS projects (
    project_id      TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT DEFAULT '',
    created_at      INTEGER NOT NULL,
    updated_at      INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'draft',
    owner           TEXT NOT NULL DEFAULT 'local_user'
);

CREATE TABLE IF NOT EXISTS recordings (
    recording_id    TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    file_path       TEXT NOT NULL,
    file_hash       TEXT NOT NULL,
    duration_ms     INTEGER NOT NULL,
    fps             REAL NOT NULL DEFAULT 10.0,
    width           INTEGER NOT NULL,
    height          INTEGER NOT NULL,
    anchor_wall_ms  INTEGER NOT NULL,
    anchor_video_ms INTEGER NOT NULL DEFAULT 0,
    exclude_regions TEXT NOT NULL DEFAULT '[]',
    created_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_recordings_project ON recordings(project_id, created_at);

CREATE TABLE IF NOT EXISTS events (
    event_id        TEXT PRIMARY KEY,
    recording_id    TEXT NOT NULL REFERENCES recordings(recording_id) ON DELETE CASCADE,
    seq             INTEGER NOT NULL,
    t_ms            INTEGER NOT NULL,
    wall_ms         INTEGER NOT NULL,
    type            TEXT NOT NULL,
    payload         TEXT NOT NULL,
    window_title    TEXT,
    masked          INTEGER NOT NULL DEFAULT 0,
    src             TEXT NOT NULL DEFAULT 'event_collector'
);
CREATE INDEX IF NOT EXISTS idx_events_rec_time ON events(recording_id, t_ms);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(recording_id, type);

CREATE TABLE IF NOT EXISTS frames (
    frame_id        TEXT PRIMARY KEY,
    recording_id    TEXT NOT NULL REFERENCES recordings(recording_id) ON DELETE CASCADE,
    t_ms            INTEGER NOT NULL,
    file_path       TEXT NOT NULL,
    ocr_text        TEXT,
    ocr_confidence  REAL,
    detected_apps   TEXT DEFAULT '[]',
    ui_elements     TEXT DEFAULT '[]',
    selected        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_frames_rec_time ON frames(recording_id, t_ms);

CREATE TABLE IF NOT EXISTS business_rules (
    rule_id         TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    question        TEXT NOT NULL,
    answer          TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT 'user',
    created_at      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS processes (
    process_id      TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    confidence      REAL NOT NULL DEFAULT 0.0,
    source_frames   TEXT NOT NULL DEFAULT '[]',
    source_events   TEXT NOT NULL DEFAULT '[]',
    created_at      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS steps (
    step_id         TEXT PRIMARY KEY,
    process_id      TEXT NOT NULL REFERENCES processes(process_id) ON DELETE CASCADE,
    ordinal         INTEGER NOT NULL,
    action          TEXT NOT NULL,
    target_app      TEXT,
    target_selector TEXT,
    value_template  TEXT,
    t_start_ms      INTEGER,
    t_end_ms        INTEGER,
    confidence      REAL NOT NULL DEFAULT 0.0,
    source          TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_steps_process_ord ON steps(process_id, ordinal);

CREATE TABLE IF NOT EXISTS specs (
    spec_id         TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    version         TEXT NOT NULL,
    doc             TEXT NOT NULL,
    confidence      REAL NOT NULL,
    status          TEXT NOT NULL DEFAULT 'draft',
    created_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_specs_project ON specs(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS prompts (
    prompt_id       TEXT PRIMARY KEY,
    spec_id         TEXT NOT NULL REFERENCES specs(spec_id) ON DELETE CASCADE,
    template_ver    TEXT NOT NULL,
    system_prompt   TEXT NOT NULL,
    user_prompt     TEXT NOT NULL,
    rendered        TEXT NOT NULL,
    sent_at         INTEGER,
    approved_by     TEXT
);

CREATE TABLE IF NOT EXISTS generated_codes (
    code_id         TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    prompt_id       TEXT NOT NULL REFERENCES prompts(prompt_id),
    version         INTEGER NOT NULL DEFAULT 1,
    root_path       TEXT NOT NULL,
    files           TEXT NOT NULL,
    static_checks   TEXT NOT NULL DEFAULT '{}',
    created_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_codes_project_ver ON generated_codes(project_id, version DESC);

CREATE TABLE IF NOT EXISTS test_runs (
    test_run_id     TEXT PRIMARY KEY,
    code_id         TEXT NOT NULL REFERENCES generated_codes(code_id) ON DELETE CASCADE,
    attempt         INTEGER NOT NULL,
    status          TEXT NOT NULL,
    step_coverage   REAL,
    output_hash     TEXT,
    stdout          TEXT,
    stderr          TEXT,
    duration_ms     INTEGER,
    started_at      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id     TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,
    ref_id          TEXT NOT NULL,
    decision        TEXT NOT NULL DEFAULT 'pending',
    decided_by      TEXT,
    decided_at      INTEGER,
    note            TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_approvals_pending ON approvals(kind, decision);

CREATE TABLE IF NOT EXISTS executions (
    execution_id    TEXT PRIMARY KEY,
    code_id         TEXT NOT NULL REFERENCES generated_codes(code_id),
    schedule_name   TEXT NOT NULL,
    cron_expr       TEXT,
    status          TEXT NOT NULL DEFAULT 'scheduled',
    exit_code       INTEGER,
    started_at      INTEGER,
    finished_at     INTEGER,
    log_path        TEXT
);
CREATE INDEX IF NOT EXISTS idx_executions_status ON executions(status, started_at);

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms           INTEGER NOT NULL,
    actor           TEXT NOT NULL,
    action          TEXT NOT NULL,
    target_type     TEXT,
    target_id       TEXT,
    detail          TEXT NOT NULL DEFAULT '{}',
    prev_hash       TEXT NOT NULL DEFAULT '',
    hash            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_logs(ts_ms);
CREATE TRIGGER IF NOT EXISTS trg_audit_no_update BEFORE UPDATE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete BEFORE DELETE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
"""

TABLES: tuple = (
    "projects",
    "recordings",
    "events",
    "frames",
    "business_rules",
    "processes",
    "steps",
    "specs",
    "prompts",
    "generated_codes",
    "test_runs",
    "approvals",
    "executions",
    "audit_logs",
)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _uid() -> str:
    return uuid.uuid4().hex


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class Database:
    """SQLite 저장소. 사용법: `with Database(path) as db: ...`."""

    def __init__(self, path: str) -> None:
        self.path = str(path)
        self.conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> "Database":
        self.connect()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def connect(self) -> sqlite3.Connection:
        """DB를 열고 스키마를 초기화한다."""
        target = Path(self.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(target), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(DDL)
        self.conn.commit()
        return self.conn

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def _db(self) -> sqlite3.Connection:
        if self.conn is None:
            return self.connect()
        return self.conn

    def audit(
        self,
        actor: str,
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[str] = None,
        detail: Optional[Dict[str, Any]] = None,
    ) -> int:
        """append-only 감사 로그에 체인 해시를 붙여 기록한다."""
        db = self._db()
        row = db.execute("SELECT hash FROM audit_logs ORDER BY audit_id DESC LIMIT 1").fetchone()
        prev = str(row["hash"]) if row else ""
        payload = {
            "actor": actor,
            "action": action,
            "target_type": target_type or "",
            "target_id": target_id or "",
            "detail": _dumps(detail or {}),
        }
        digest = hashlib.sha256((prev + _dumps(payload)).encode("utf-8")).hexdigest()
        cursor = db.execute(
            "INSERT INTO audit_logs(ts_ms,actor,action,target_type,target_id,detail,prev_hash,hash) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (_now_ms(), actor, action, target_type, target_id, _dumps(detail or {}), prev, digest),
        )
        db.commit()
        return int(cursor.lastrowid)

    def create_project(self, name: str, description: str = "") -> str:
        project_id = _uid()
        now = _now_ms()
        self._db().execute(
            "INSERT INTO projects(project_id,name,description,created_at,updated_at,status,owner) "
            "VALUES(?,?,?,?,?,?,?)",
            (project_id, name, description, now, now, "draft", "local_user"),
        )
        self._db().commit()
        self.audit("user", "project.create", "project", project_id, {"name": name})
        return project_id

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        row = self._db().execute(
            "SELECT * FROM projects WHERE project_id=?", (project_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_projects(self) -> List[Dict[str, Any]]:
        rows = self._db().execute(
            "SELECT * FROM projects ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def save_recording(
        self,
        project_id: str,
        file_path: str = "",
        file_hash: str = "",
        duration_ms: int = 0,
        fps: float = 10.0,
        width: int = 0,
        height: int = 0,
        anchor_wall_ms: Optional[int] = None,
        exclude_regions: Optional[List[List[int]]] = None,
    ) -> str:
        recording_id = _uid()
        self._db().execute(
            "INSERT INTO recordings(recording_id,project_id,file_path,file_hash,duration_ms,fps,"
            "width,height,anchor_wall_ms,anchor_video_ms,exclude_regions,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                recording_id,
                project_id,
                file_path,
                file_hash,
                duration_ms,
                fps,
                width,
                height,
                anchor_wall_ms or _now_ms(),
                0,
                _dumps(exclude_regions or []),
                _now_ms(),
            ),
        )
        self._db().commit()
        self.audit("system", "record.save", "recording", recording_id)
        return recording_id

    def insert_events(self, recording_id: str, events: List[Dict[str, Any]]) -> int:
        db = self._db()
        count = 0
        for seq, event in enumerate(events or [], start=1):
            event_id = _uid()
            t_ms = int(float(event.get("timestamp", 0.0)) * 1000)
            db.execute(
                "INSERT INTO events(event_id,recording_id,seq,t_ms,wall_ms,type,payload,window_title,masked,src) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    event_id,
                    recording_id,
                    seq,
                    t_ms,
                    t_ms,
                    str(event.get("event_type", "unknown")),
                    _dumps(event),
                    event.get("window_title", ""),
                    int(bool(event.get("sensitive", False))),
                    "event_collector",
                ),
            )
            count += 1
        db.commit()
        if count:
            self.audit("system", "events.save", "recording", recording_id, {"count": count})
        return count

    def insert_frames(self, recording_id: str, observations: List[Dict[str, Any]]) -> int:
        db = self._db()
        count = 0
        for obs in observations or []:
            if obs.get("source") != "video":
                continue
            meta = obs.get("metadata") or {}
            ocr = meta.get("ocr") or {}
            frame_id = _uid()
            db.execute(
                "INSERT INTO frames(frame_id,recording_id,t_ms,file_path,ocr_text,ocr_confidence,"
                "detected_apps,ui_elements,selected) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    frame_id,
                    recording_id,
                    int(float(obs.get("timestamp", 0.0)) * 1000),
                    str(meta.get("frame_path", "")),
                    str(obs.get("ocr_text", "") or ""),
                    float(ocr.get("confidence", 0.0) or 0.0),
                    _dumps(ocr.get("detected_apps", [])),
                    _dumps(ocr.get("ui_elements", [])),
                    int(bool(meta.get("frame_path"))),
                ),
            )
            count += 1
        db.commit()
        if count:
            self.audit("system", "frames.save", "recording", recording_id, {"count": count})
        return count

    def save_business_rules(self, project_id: str, answers: Dict[str, Any]) -> int:
        db = self._db()
        for question, answer in (answers or {}).items():
            db.execute(
                "INSERT INTO business_rules(rule_id,project_id,question,answer,source,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (_uid(), project_id, str(question), str(answer), "user", _now_ms()),
            )
        db.commit()
        return len(answers or {})

    def save_spec(self, project_id: str, spec: Dict[str, Any]) -> str:
        spec_id = str(spec.get("spec_id") or _uid())
        confidence = 0.8
        steps = spec.get("steps") or []
        if steps:
            confidence = sum(float(s.get("confidence", 0.0)) for s in steps) / len(steps)
        self._db().execute(
            "INSERT OR REPLACE INTO specs(spec_id,project_id,version,doc,confidence,status,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (spec_id, project_id, "1.0", _dumps(spec), confidence, "draft", _now_ms()),
        )
        self._db().commit()
        self.audit("role:process_miner", "spec.save", "spec", spec_id)
        return spec_id

    def save_process_and_steps(self, project_id: str, spec: Dict[str, Any]) -> str:
        process_id = _uid()
        db = self._db()
        db.execute(
            "INSERT INTO processes(process_id,project_id,name,confidence,source_frames,source_events,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (process_id, project_id, str(spec.get("name", "workflow")), 0.8, "[]", "[]", _now_ms()),
        )
        for ordinal, step in enumerate(spec.get("steps") or [], start=1):
            meta = step.get("metadata") or {}
            db.execute(
                "INSERT INTO steps(step_id,process_id,ordinal,action,target_app,target_selector,"
                "value_template,t_start_ms,t_end_ms,confidence,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    str(step.get("step_id") or _uid()),
                    process_id,
                    ordinal,
                    str(step.get("action", "")),
                    str(step.get("window_title", "") or ""),
                    _dumps({"x": step.get("x", 0), "y": step.get("y", 0)}),
                    str(step.get("key", "") or ""),
                    int(float(meta.get("timestamp", 0)) * 1000) or None,
                    None,
                    float(step.get("confidence", 0.0)),
                    _dumps(meta),
                ),
            )
        db.commit()
        self.audit("role:process_miner", "process.save", "process", process_id)
        return process_id

    def save_prompt(self, spec_id: str, prompt_bundle: Dict[str, Any], sent: bool = False) -> str:
        prompt_id = _uid()
        self._db().execute(
            "INSERT INTO prompts(prompt_id,spec_id,template_ver,system_prompt,user_prompt,rendered,sent_at,approved_by) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                prompt_id,
                spec_id,
                "1.0",
                str(prompt_bundle.get("system_prompt", "")),
                str(prompt_bundle.get("user_prompt", "")),
                _dumps(prompt_bundle),
                _now_ms() if sent else None,
                None,
            ),
        )
        self._db().commit()
        self.audit("role:prompt_engineer", "prompt.save", "prompt", prompt_id, {"sent": sent})
        return prompt_id

    def save_generated_code(
        self,
        project_id: str,
        prompt_id: str,
        generated: Dict[str, Any],
        test_report: Optional[Dict[str, Any]] = None,
        root_path: str = "",
    ) -> str:
        files = generated.get("files") or {}
        code_id = hashlib.sha256(_dumps(files).encode("utf-8")).hexdigest()[:24]
        file_list = [
            {
                "path": name,
                "hash": hashlib.sha256(str(content).encode("utf-8")).hexdigest()[:16],
                "bytes": len(str(content).encode("utf-8")),
            }
            for name, content in sorted(files.items())
        ]
        self._db().execute(
            "INSERT OR REPLACE INTO generated_codes(code_id,project_id,prompt_id,version,root_path,files,static_checks,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                code_id,
                project_id,
                prompt_id,
                1,
                root_path,
                _dumps(file_list),
                _dumps(test_report or {}),
                _now_ms(),
            ),
        )
        self._db().commit()
        self.audit("role:developer", "code.save", "code", code_id)
        if test_report is not None:
            self.save_test_run(code_id, test_report)
        return code_id

    def save_test_run(self, code_id: str, report: Dict[str, Any], attempt: int = 1) -> str:
        test_run_id = _uid()
        passed = bool(report.get("passed", False))
        self._db().execute(
            "INSERT INTO test_runs(test_run_id,code_id,attempt,status,step_coverage,output_hash,stdout,stderr,duration_ms,started_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                test_run_id,
                code_id,
                attempt,
                "pass" if passed else "fail",
                1.0 if passed else 0.0,
                "",
                "",
                _dumps(report.get("errors", [])),
                0,
                _now_ms(),
            ),
        )
        self._db().commit()
        self.audit("role:qa", "test.run", "code", code_id, {"passed": passed})
        return test_run_id

    def save_approval(
        self,
        project_id: str,
        kind: str,
        ref_id: str,
        decision: str = "pending",
        decided_by: Optional[str] = None,
        note: str = "",
    ) -> str:
        approval_id = _uid()
        self._db().execute(
            "INSERT INTO approvals(approval_id,project_id,kind,ref_id,decision,decided_by,decided_at,note) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                approval_id,
                project_id,
                kind,
                ref_id,
                decision,
                decided_by,
                _now_ms() if decision != "pending" else None,
                note,
            ),
        )
        self._db().commit()
        self.audit("user", "approval.decide", kind, ref_id, {"decision": decision})
        return approval_id

    def is_approved(self, kind: str, ref_id: str) -> bool:
        row = self._db().execute(
            "SELECT 1 FROM approvals WHERE kind=? AND ref_id=? AND decision='approved' LIMIT 1",
            (kind, ref_id),
        ).fetchone()
        return row is not None

    def save_execution(
        self,
        code_id: str,
        schedule_name: str,
        cron_expr: Optional[str] = None,
        status: str = "scheduled",
        log_path: str = "",
    ) -> str:
        execution_id = _uid()
        self._db().execute(
            "INSERT INTO executions(execution_id,code_id,schedule_name,cron_expr,status,started_at,log_path) "
            "VALUES(?,?,?,?,?,?,?)",
            (execution_id, code_id, schedule_name, cron_expr, status, _now_ms() if status != "scheduled" else None, log_path),
        )
        self._db().commit()
        self.audit("system", "exec.save", "code", code_id, {"status": status})
        return execution_id

    def save_pipeline_result(
        self,
        project_name: str,
        result: Dict[str, Any],
        out_dir: str = "",
        answers: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """파이프라인 결과 전체를 한 프로젝트에 저장한다."""
        project_id = self.create_project(project_name)
        recording_id = self.save_recording(
            project_id,
            file_path=str(result.get("video_path") or ""),
            file_hash="",
        )
        events_count = self.insert_events(recording_id, result.get("events") or [])
        frames_count = self.insert_frames(recording_id, result.get("observations") or [])
        if answers:
            self.save_business_rules(project_id, answers)
        process_id = self.save_process_and_steps(project_id, result.get("spec") or {})
        spec_id = self.save_spec(project_id, result.get("spec") or {})
        prompt_id = self.save_prompt(spec_id, result.get("prompt_bundle") or {})
        code_id = self.save_generated_code(
            project_id,
            prompt_id,
            result.get("generated_code") or {},
            result.get("test_report"),
            root_path=str(Path(out_dir) / "generated"),
        )
        return {
            "project_id": project_id,
            "recording_id": recording_id,
            "process_id": process_id,
            "spec_id": spec_id,
            "prompt_id": prompt_id,
            "code_id": code_id,
            "events_count": events_count,
            "frames_count": frames_count,
        }

    def counts(self) -> Dict[str, int]:
        """테이블별 행 수(검증/리포트용)."""
        result: Dict[str, int] = {}
        db = self._db()
        for table in TABLES:
            result[table] = int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        return result

    def audit_chain_valid(self) -> bool:
        """감사 로그 체인 해시가 이어지는지 검증한다."""
        rows = self._db().execute(
            "SELECT prev_hash,hash,actor,action,target_type,target_id,detail FROM audit_logs ORDER BY audit_id"
        ).fetchall()
        prev = ""
        for row in rows:
            payload = {
                "actor": row["actor"],
                "action": row["action"],
                "target_type": row["target_type"] or "",
                "target_id": row["target_id"] or "",
                "detail": row["detail"],
            }
            digest = hashlib.sha256((prev + _dumps(payload)).encode("utf-8")).hexdigest()
            if row["prev_hash"] != prev or row["hash"] != digest:
                return False
            prev = row["hash"]
        return True
