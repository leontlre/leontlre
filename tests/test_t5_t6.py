"""T5(승인 게이트/UI) / T6(SQLite 저장) 테스트."""

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import approve as approve_cli  # noqa: E402
from src.approval import (  # noqa: E402
    ApprovalGate,
    ApprovalRequired,
    ApprovalStore,
    build_request,
    code_id_for_files,
    render_page,
)
from src.pipeline import run_pipeline  # noqa: E402
from src.samples.make_sample import write_sample_events  # noqa: E402
from src.storage.db import Database, TABLES  # noqa: E402


# ---------------- T5 ----------------


def test_code_id_changes_with_content() -> None:
    assert code_id_for_files({"main.py": "a"}) != code_id_for_files({"main.py": "b"})


def test_build_request_detects_risk_and_writes_diff(tmp_path: Path) -> None:
    gen = tmp_path / "generated"
    gen.mkdir()
    (gen / "main.py").write_text(
        "import shutil\nshutil.rmtree('C:/Users/x')\n", encoding="utf-8"
    )
    (tmp_path / "spec.yaml").write_text(
        json.dumps({"spec_id": "s1", "steps": []}), encoding="utf-8"
    )
    (tmp_path / "test_report.json").write_text(
        json.dumps({"passed": True}), encoding="utf-8"
    )
    request = build_request(str(tmp_path))
    assert request.code_id
    assert "파일 삭제" in request.risk_flags
    assert request.test_passed is True
    request_file = tmp_path / "approvals" / "requests" / f"{request.code_id}.json"
    assert request_file.exists()

    # 두 번째 호출은 이전 버전과 diff를 만든다
    (gen / "main.py").write_text("print('safe')\n", encoding="utf-8")
    second = build_request(str(tmp_path))
    assert second.code_id != request.code_id
    assert "shutil.rmtree" in second.diff_text


def test_gate_scopes_and_consumption(tmp_path: Path) -> None:
    store = ApprovalStore(str(tmp_path / "decisions.jsonl"))
    gate = ApprovalGate(store)

    with pytest.raises(ApprovalRequired):
        gate.check("code_once")

    store.decide("code_once", "once")
    assert gate.check("code_once")[0] is True
    with pytest.raises(ApprovalRequired):
        gate.check("code_once")

    store.decide("code_perm", "permanent")
    assert gate.check("code_perm")[0] is True
    assert gate.check("code_perm")[0] is True

    store.decide(
        "code_cond",
        "conditional",
        conditions={"dry_run": True},
    )
    with pytest.raises(ApprovalRequired):
        gate.check("code_cond", context={"dry_run": False}, consume=False)
    assert gate.check("code_cond", context={"dry_run": True}, consume=False)[0] is True


def test_render_page_escapes_html(tmp_path: Path) -> None:
    from src.approval import ApprovalRequest

    request = ApprovalRequest(
        code_id="x",
        files={"main.py": "print(1)"},
        diff_text="<script>alert('x')</script>",
        risk_flags=["<b>위험</b>"],
    )
    page = render_page([request], ApprovalStore(str(tmp_path / "d.jsonl")))
    assert "&lt;script&gt;" in page
    assert "<script>" not in page
    assert "&lt;b&gt;" in page


def test_approve_cli_flow(tmp_path: Path) -> None:
    gen = tmp_path / "generated"
    gen.mkdir()
    (gen / "main.py").write_text("print('ok')\n", encoding="utf-8")
    base = ["--out", str(tmp_path)]
    assert approve_cli.main(base + ["--create"]) == 0
    created = json.loads(
        (tmp_path / "approvals" / "requests").glob("*.json").__next__().read_text(encoding="utf-8")
    )
    code_id = created["code_id"]
    assert approve_cli.main(base + ["--approve", code_id, "--scope", "permanent"]) == 0
    assert approve_cli.main(base + ["--check", code_id]) == 0


# ---------------- T6 ----------------


def test_db_initializes_all_tables(tmp_path: Path) -> None:
    with Database(str(tmp_path / "test.db")) as db:
        counts = db.counts()
        assert set(counts) == set(TABLES)
        assert all(v == 0 for v in counts.values())
        fk = db._db().execute("PRAGMA foreign_keys").fetchone()[0]
        assert fk == 1


def test_db_save_pipeline_result_and_audit_chain(tmp_path: Path) -> None:
    result: dict = {
        "video_path": str(tmp_path / "work.avi"),
        "events": [
            {"timestamp": 0.1, "event_type": "mouse_click", "window_title": "Excel", "sensitive": False}
        ],
        "observations": [
            {
                "timestamp": 0.5,
                "source": "video",
                "ocr_text": "저장",
                "metadata": {
                    "frame_path": str(tmp_path / "f.jpg"),
                    "ocr": {"confidence": 0.9, "ui_elements": [], "detected_apps": ["Excel"]},
                },
            }
        ],
        "spec": {"spec_id": "s1", "name": "demo", "steps": [{"confidence": 0.9}]},
        "prompt_bundle": {"system_prompt": "s", "user_prompt": "u"},
        "generated_code": {"files": {"main.py": "print(1)\n"}},
        "test_report": {"passed": True, "errors": []},
    }
    with Database(str(tmp_path / "test.db")) as db:
        ids = db.save_pipeline_result("demo", result, str(tmp_path), answers={"q": "a"})
        counts = db.counts()
        assert ids["project_id"]
        assert counts["events"] == 1
        assert counts["frames"] == 1
        assert counts["business_rules"] == 1
        assert counts["specs"] == 1
        assert counts["prompts"] == 1
        assert counts["generated_codes"] == 1
        assert counts["test_runs"] == 1
        assert counts["audit_logs"] > 0
        assert db.audit_chain_valid() is True


def test_db_approval_and_append_only_audit(tmp_path: Path) -> None:
    with Database(str(tmp_path / "test.db")) as db:
        project = db.create_project("p")
        db.save_approval(project, "code_execute", "code_id", "approved", "user", "ok")
        assert db.is_approved("code_execute", "code_id") is True
        db.audit("user", "test.action")
        with pytest.raises(sqlite3.Error):
            db._db().execute("UPDATE audit_logs SET action='hack' WHERE audit_id=1")
        with pytest.raises(sqlite3.Error):
            db._db().execute("DELETE FROM audit_logs WHERE audit_id=1")


def test_pipeline_persists_to_db(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    write_sample_events(str(events))
    db_path = str(tmp_path / "pipeline.db")
    summary = run_pipeline(
        events_path=str(events),
        out_dir=str(tmp_path / "out"),
        db_path=db_path,
        project_name="파일럿",
    )
    assert summary["status"] == "success"
    assert summary["db_saved"] is True
    assert summary["db_result"]["project_id"]
    with Database(db_path) as db:
        assert db.counts()["events"] > 0
        assert db.counts()["audit_logs"] > 0
        assert db.get_project(summary["db_result"]["project_id"])["name"] == "파일럿"
