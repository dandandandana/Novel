from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novel_rag.index import SqliteIndex, search_isolated
from novel_rag.layout import story_index_path
from novel_rag.outline import get_outline_stack
from novel_rag.planning import (
    OUTLINE_CONSTRAINT_FIELDS,
    build_planning_request,
    prepare_outline_for_planning,
    retrieve_planning_context,
)


LIBRARY = ROOT / "novel-rag"
INDEX = LIBRARY / "index"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--library", default=str(LIBRARY))
    parser.add_argument("--index", default=None)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    library = Path(args.library).resolve()
    index_root = Path(args.index).resolve() if args.index else library / "index"
    tests = []
    for cases_path in sorted((library / "stories").glob("*/retrieval-tests.yaml")):
        cases = yaml.safe_load(cases_path.read_text(encoding="utf-8")) or {}
        tests.extend(cases.get("tests", []))
    if not tests:
        raise AssertionError("没有发现任何小说检索回归用例")
    failures: list[str] = []
    for case in tests:
        if case.get("planning_context"):
            identity = case["planning_context"]
            request = build_planning_request(
                story_id=case["story_id"],
                timeline_id=case["timeline_id"],
                volume=int(identity["volume"]),
                chapter=int(identity["chapter"]),
                scene=identity.get("scene"),
                user_request=str(identity.get("user_request", "检索回归")),
            )
            preparation = prepare_outline_for_planning(library, index_root, request)
            context = retrieve_planning_context(library, index_root, preparation)["retrieved_context"]
            ids = {str(item["source_id"]) for item in context["source_index"]}
            statuses = {str(item["status"]) for item in context["source_index"]}
            actual_levels = [str(item["outline_level"]) for item in preparation.stack_value["sources"]]
            expected_levels = [str(value) for value in case.get("expected_outline_levels", [])]
            if expected_levels and actual_levels != expected_levels:
                failures.append(f"{case['id']}: outline_levels={actual_levels} expected={expected_levels}")
            constraint_ids = {
                str(item["constraint_id"])
                for field in OUTLINE_CONSTRAINT_FIELDS
                for item in preparation.resolved_outline_contract.get(field, [])
                if isinstance(item, dict) and item.get("constraint_id")
            }
            missing_constraints = set(case.get("expected_constraint_ids", [])) - constraint_ids
            if missing_constraints:
                failures.append(f"{case['id']}: missing_constraints={sorted(missing_constraints)}")
            expected_node_count = case.get("expected_chapter_node_count")
            if expected_node_count is not None:
                actual_node_count = sum(
                    1 for node in preparation.resolved_outline_contract.get("outline_nodes", [])
                    if isinstance(node, dict) and node.get("scope") == "chapter"
                )
                if actual_node_count != expected_node_count:
                    failures.append(
                        f"{case['id']}: chapter_node_count={actual_node_count} expected={expected_node_count}"
                    )
        elif case.get("outline_stack"):
            identity = case["outline_stack"]
            stack = get_outline_stack(
                library, index_root, story_id=case["story_id"], timeline_id=case["timeline_id"],
                volume=identity.get("volume"), chapter=identity.get("chapter"), scene=identity.get("scene"),
            )
            ids_in_order = [source["document_id"] for source in stack.sources]
            ids = set(ids_in_order)
            statuses = {"active"}
            expected_order = case.get("expected_document_order", [])
            if expected_order and ids_in_order != expected_order:
                failures.append(f"{case['id']}: order={ids_in_order} expected={expected_order}")
        elif case.get("exact_metadata") is not None:
            document_type = None
            if len(case.get("document_types", [])) == 1:
                document_type = case["document_types"][0]
            results = SqliteIndex(story_index_path(index_root, case["story_id"])).filter_documents(
                case["story_id"], case["timeline_id"], document_type=document_type,
                statuses=case.get("statuses"), metadata_filters=case.get("exact_metadata"),
            )
            ids = {item.document_id for item in results}
            statuses = {item.status for item in results}
        else:
            results = search_isolated(
                index_root,
                case["query"],
                case["story_id"],
                case["timeline_id"],
                document_types=case.get("document_types"),
                statuses=case.get("statuses"),
                limit=20,
                include_shared=case.get("include_shared", True),
            )
            ids = {item.document_id for item in results}
            statuses = {item.status for item in results}
        missing = set(case.get("expected_document_ids", [])) - ids
        forbidden_ids = set(case.get("forbidden_document_ids", [])) & ids
        forbidden_statuses = set(case.get("forbidden_statuses", [])) & statuses
        if missing or forbidden_ids or forbidden_statuses:
            failures.append(
                f"{case['id']}: missing={sorted(missing)} "
                f"forbidden_ids={sorted(forbidden_ids)} "
                f"forbidden_statuses={sorted(forbidden_statuses)} returned={sorted(ids)}"
            )
    if failures:
        raise AssertionError("\n".join(failures))
    print(f"retrieval_cases={len(tests)} failures=0")


if __name__ == "__main__":
    main()
