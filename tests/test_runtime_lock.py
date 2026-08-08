from __future__ import annotations

import os

import pytest
import yaml

from novel_rag.runtime import RuntimeOrchestratorError, RuntimeTaskLock


def test_concurrent_task_lock_is_rejected(tmp_path):
    root = tmp_path / "task"
    first = RuntimeTaskLock(root)
    first.acquire()
    try:
        with pytest.raises(RuntimeOrchestratorError) as caught:
            RuntimeTaskLock(root).acquire()
        assert caught.value.code == "RUNTIME_TASK_LOCKED"
    finally:
        first.release()


def test_stale_lock_is_reclaimed(tmp_path):
    root = tmp_path / "task"
    root.mkdir()
    (root / "lock.yaml").write_text(yaml.safe_dump({"runtime_lock": {"owner": "dead", "pid": 99999999, "acquired_epoch": 0}}), encoding="utf-8")
    lock = RuntimeTaskLock(root, stale_after_seconds=1)
    lock.acquire()
    try:
        assert lock.acquired
    finally:
        lock.release()
