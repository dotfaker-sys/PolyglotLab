"""统一任务事件模型（15.1 / 40.1）：版本化 JSONL 封套、状态迁移与拒绝静默继续。"""
from __future__ import annotations

import json
from typing import Any

EVENT_SCHEMA_VERSION = "task-event/1.0"
TERMINAL_STATES = ("COMPLETED", "FAILED", "CANCELLED", "TIMEOUT")
STATES = ("CREATED", "VALIDATED", "RUNNING", "CANCELLING", "TERMINATING",
          "FINALIZING") + TERMINAL_STATES
TRANSITIONS = {
    "CREATED": ("VALIDATED", "FAILED"),
    "VALIDATED": ("RUNNING", "CANCELLED", "FAILED"),
    "RUNNING": ("CANCELLING", "TERMINATING", "FINALIZING", "TIMEOUT", "FAILED"),
    "CANCELLING": ("TERMINATING", "CANCELLED"),
    "TERMINATING": ("FINALIZING", "FAILED"),
    "FINALIZING": ("COMPLETED", "FAILED"),
}


class TaskEventLog:
    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.state = "CREATED"
        self.events: list[dict] = [self._event("CREATED", {"schema_ok": True})]

    def _event(self, event: str, payload: dict) -> dict:
        return {"schema": EVENT_SCHEMA_VERSION, "run_id": self.run_id,
                "state": self.state, "event": event, "payload": payload}

    def transition(self, target: str, **payload: Any) -> dict:
        allowed = TRANSITIONS.get(self.state, ())
        if target not in allowed:
            return {"status": "FAIL", "reason": "ILLEGAL_TRANSITION",
                    "from": self.state, "to": target, "allowed": list(allowed),
                    "note": "协议不兼容不能静默继续（43.1 I-B）"}
        self.state = target
        ev = self._event("STATE_CHANGE", payload)
        self.events.append(ev)
        return {"status": "PASS", "state": self.state, "event": ev}

    def envelope(self) -> str:
        return "\n".join(json.dumps(e, ensure_ascii=False, sort_keys=True)
                         for e in self.events) + "\n"

    def summary(self) -> dict:
        return {"run_id": self.run_id, "state": self.state,
                "event_count": len(self.events),
                "is_terminal": self.state in TERMINAL_STATES,
                "states_visited": [e["state"] for e in self.events]}
