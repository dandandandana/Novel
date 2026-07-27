from __future__ import annotations

import json
from pathlib import Path

from novel_rag.judgment_contract import canonicalize_generation_plan, collect_contract_issues, parse_response


FIXTURE = Path(__file__).parent / "fixtures/judgment-real-02-response.json"


def test_captured_real_02_list_is_losslessly_wrapped_and_complete_stays_illegal():
    raw = FIXTURE.read_text(encoding="utf-8")
    plan = parse_response(raw)
    ids = [row["outline_node_id"] for row in plan["outline_coverage"]]
    canonical, report = canonicalize_generation_plan(plan, ids)
    assert report["changes"] == [{"path": "outline_coverage", "operation": "list_to_mapping"}]
    assert canonical["outline_coverage"]["nodes"] == plan["outline_coverage"]
    invalid = [issue for issue in collect_contract_issues(canonical) if issue.code == "JUDGMENT_OUTPUT_INVALID_ENUM"]
    assert invalid
    assert any("disposition" in issue.path and "complete" in issue.message for issue in invalid)
    assert json.loads(raw)["generation_plan"]["scenes"][3]["nodes"][0]["importance"] == "S"
