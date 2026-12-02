"""The routing eval (evals/routing.py, evals/routing.jsonl): offline only. The scorer runs on round-4 runs
kept in evals/fixtures/routing_round4_sample.json; no Claude API, network or school site."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evals import gen_routing, harness, llm, routing, run
from kw_mcp import public_api as pa

SAMPLE = json.loads((Path(routing.EVALS) / "fixtures" / "routing_round4_sample.json").read_text(encoding="utf-8"))["runs"]
REQUIRED = ("id", "category", "question", "needs", "expected_tools", "must_include", "must_not", "notes", "first_tools",
            "forbid_first", "intents", "max_search_calls", "max_empty_searches", "max_tool_calls", "expect", "judge")


def _case(**kw):
    base = {"id": "x", "category": "은어·줄임말", "question": "q", "first_tools": {"pc": ["school_notices"]},
            "forbid_first": [], "intents": [], "max_search_calls": 2, "max_empty_searches": 1, "max_tool_calls": 4}
    return base | kw


def _run(*calls):
    """A run from (name, input, result, turn) tuples, recorded the way harness.answer records them."""
    tool_calls, trace = [], []
    for name, args, result, turn in calls:
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        tool_calls.append({"name": name, "input": args, "is_error": False, "chars": len(text), "turn": turn})
        trace += [{"role": "tool_call", "name": name, "content": json.dumps(args)},
                  {"role": "tool_result", "name": name, "is_error": False, "content": text}]
    return {"tool_calls": tool_calls, "trace": trace}


ROW = {"title": "2025학년도 운해장학재단 장학생 선발 안내", "url": "https://www.kw.ac.kr/x", "posted_date": "2025-03-04",
       "archived": True}


# --- parsing search results ---------------------------------------------------------------------------

@pytest.mark.parametrize(("result", "rows"), [
    ([ROW, ROW], 2),                                                         # bridge today: a bare list
    ({"notices": [ROW], "configured": True}, 1),                             # PC, and the bridge's coming dict
    ({"notices": [], "tried": ["운해 장학"], "next": "academic_calendar"}, 0),  # a true zero with pointers
    ({"notices": [ROW, {"hint": "학사일정은 academic_calendar"}]}, 1),         # hint rows don't count
    ([{"kind": "hint", "text": "다른 말로"}, {"type": "hint"}, {"note": "x"}], 0),
    ({"error": "not_found", "post_id": "1"}, 0),
    ("Error executing tool: 없는 공지 분류입니다", None),                      # not JSON: unknown, not zero
])
def test_notice_rows_handles_every_result_shape(result, rows):
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    assert routing.count_rows(text) == rows


def test_wilson_interval_matches_known_values():
    lo, hi = routing.wilson(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.2775, abs=1e-3)
    lo, hi = routing.wilson(10, 10)
    assert lo == pytest.approx(0.7225, abs=1e-3) and hi == 1.0
    lo, hi = routing.wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-3) and hi == pytest.approx(0.7634, abs=1e-3)
    assert routing.wilson(0, 0) == (0.0, 1.0)


# --- scoring stored round-4 runs ------------------------------------------------------------------------

def test_round4_sn09_is_a_zero_result_loop():
    """'자퇴 말고 휴학 신청 공지 ㄱ': get_academic_status, then four empty school_notices, then school_guide."""
    case = _case(first_tools={"pc": ["school_notices"]}, intents=[{"name": "find", "pc": ["school_notices"]}],
                 expect={"result_title_contains": ["휴학"]})
    g = routing.score_case(case, SAMPLE["sn09"])
    assert g["first_turn"] == ["get_academic_status"] and not g["first_turn_known"]
    assert not g["first_tool_ok"]
    assert g["search_calls"] == 4 and g["empty_searches"] == 4 and g["zero_result_loop"]
    assert g["calls_to_first_hit"] is None and g["intent_coverage"] == 1.0
    assert not g["budget_ok"] and g["expect"] == {"result_title_contains": False}
    assert set(g["failed"]) == {"first_tool_ok", "no_zero_loop", "empty_ok", "budget_ok", "expect_ok"}
    # the same run passes routing when the case allows get_academic_status first and has no budgets
    loose = _case(first_tools={"pc": ["get_academic_status"]}, max_search_calls=None, max_empty_searches=None,
                  max_tool_calls=None)
    assert routing.score_case(loose, SAMPLE["sn09"])["failed"] == ["no_zero_loop"]  # 4 empty searches is a loop


def test_round4_sc08_hits_then_loops():
    """school_guide first, one search with rows, then two empty ones ('근로장학, 국가근로, 근로')."""
    g = routing.score_case(_case(first_tools={"pc": ["school_guide", "school_notices"]}), SAMPLE["sc08"])
    assert g["first_tool_ok"] and g["calls_to_first_hit"] == 2
    assert g["search_calls"] == 3 and g["empty_searches"] == 2 and g["zero_result_loop"]


def test_round4_ac04_search_rows_reads_and_expect():
    """'국장 지급 공지 첨부에 내 이름 있는지 봐줘': a search with rows, a read, then get_scholarships."""
    case = _case(intents=[{"name": "find", "pc": ["school_notices"]}, {"name": "read", "pc": ["read_school_notice"]}],
                 expect={"result_title_contains": ["국가장학금"], "read_ok": True, "no_read": False},
                 forbid_first=["get_scholarships", "my_scholarships"])
    g = routing.score_case(case, SAMPLE["ac04"])
    assert g["first_tool_ok"] and g["calls_to_first_hit"] == 1 and g["empty_searches"] == 0
    assert g["intent_coverage"] == 1.0 and g["read_refusals"] == {}
    assert g["expect"] == {"result_title_contains": True, "read_ok": True, "no_read": True}
    assert g["pass"]
    must_not_read = routing.score_case(_case(expect={"no_read": True}), SAMPLE["ac04"])
    assert must_not_read["expect"] == {"no_read": False} and not must_not_read["pass"]
    forbidden = routing.score_case(_case(forbid_first=["school_notices"]), SAMPLE["ac04"])
    assert not forbidden["first_tool_ok"]


def test_round4_dl01_personal_and_old_questions_fall_back_to_expected_tools():
    g = routing.score_case({"expected_tools": ["this_week"], "id": "dl01"}, SAMPLE["dl01"])
    assert g["first_tool_ok"] and g["search_calls"] == 0 and g["calls_to_first_hit"] is None and g["pass"]


# --- first turn, intents, budgets, archive -----------------------------------------------------------------

def test_first_turn_uses_turn_numbers_for_parallel_calls():
    menu = {"date": "2026-11-07", "meals": []}
    both = _run(("this_week", {}, {"items": []}, 0), ("cafeteria_menu", {}, menu, 0))
    case = _case(first_tools={"pc": ["this_week", "cafeteria_menu"]},
                 intents=[{"name": "tasks", "pc": ["this_week"]}, {"name": "menu", "pc": ["cafeteria_menu"]}])
    g = routing.score_case(case, both)
    assert g["first_turn"] == ["this_week", "cafeteria_menu"] and g["first_tool_ok"] and g["intent_coverage"] == 1.0
    one_missing = routing.score_case(case, _run(("this_week", {}, {"items": []}, 0)))
    assert one_missing["intent_coverage"] == 0.5 and one_missing["intents_missed"] == ["menu"] and not one_missing["pass"]
    stray = _run(("this_week", {}, {"items": []}, 0), ("get_grades", {}, {}, 0))
    assert not routing.score_case(case, stray)["first_tool_ok"]  # every first-turn call must be allowed
    partner = routing.score_case(case | {"parallel_ok": {"pc": ["get_grades"]}}, stray)
    assert partner["first_tool_ok"]


def test_no_tool_answer_is_ok_only_when_the_case_allows_it():
    empty = {"tool_calls": [], "trace": []}
    assert not routing.score_case(_case(), empty)["first_tool_ok"]
    assert routing.score_case(_case(allow_no_tool=True), empty)["first_tool_ok"]


def test_archive_expectation_and_search_budget():
    old = {"notices": [ROW]}
    live = {"notices": [ROW | {"archived": False, "posted_date": "2026-10-01"}]}
    case = _case(expect={"archived_year": 2025, "result_title_contains": ["운해"]}, max_search_calls=1)
    g = routing.score_case(case, _run(("school_notices", {"query": "운해"}, old, 0)))
    assert g["pass"] and g["calls_to_first_hit"] == 1
    g = routing.score_case(case, _run(("school_notices", {"query": "운해"}, live, 0)))
    assert g["expect"] == {"archived_year": False, "result_title_contains": True}
    g = routing.score_case(case, _run(("school_notices", {"query": "운해 장학금"}, {"notices": []}, 0),
                                      ("school_notices", {"query": "운해"}, old, 1)))
    assert g["empty_searches"] == 1 and g["zero_result_loop"] and g["calls_to_first_hit"] == 2  # 2 searches > 1


def test_bridge_surface_counts_list_results_and_bridge_reads():
    case = _case(first_tools={"pc": ["school_notices"], "bridge": ["search_notices", "latest_notices"]},
                 expect={"search_category_contains": ["총학생회"], "no_read": True})
    run_ = _run(("search_notices", {"query": "총학", "category": "총학생회"}, [], 0),
                ("latest_notices", {"category": "총학생회"}, [ROW], 1))
    g = routing.score_case(case, run_, surface="bridge")
    assert g["first_tool_ok"] and g["search_calls"] == 1 and g["empty_searches"] == 1 and g["calls_to_first_hit"] == 2
    assert g["pass"]
    run_["tool_calls"].append({"name": "read_notice", "input": {"url": "x"}, "is_error": True, "chars": 10, "turn": 2})
    run_["trace"].append({"role": "tool_result", "name": "read_notice", "is_error": True,
                          "content": "광운대 공지 사이트(...) 주소만 읽습니다(www.kwu-studentcouncil.co.kr)."})
    g = routing.score_case(case, run_, surface="bridge")
    assert g["read_refusals"] == {"off_list": 1} and g["expect"]["no_read"] is False


def test_unknown_expect_key_fails():
    assert routing.score_case(_case(expect={"typo": 1}), _run(("school_notices", {}, [ROW], 0)))["checks"]["expect_ok"] is False


def test_summary_has_rates_with_intervals_and_failing_cases():
    rows = [routing.make_row(_case(id=cid, question=cid), SAMPLE[cid], 1) for cid in ("sn09", "ac04")]
    text = routing.summarize(rows, [], {"round": 1})
    assert "| 은어·줄임말 | 2 | 1/2 (" in text and "| 전체 | 2 |" in text
    assert "- sn09 [은어·줄임말] failed" in text and "ac04 [" not in text.split("## Failing cases")[1]


# --- the case file ----------------------------------------------------------------------------------------

def _server_tools() -> set[str]:
    from kw_mcp import server as srv

    return {t.name for t in asyncio.run(srv.mcp.list_tools())}


def test_routing_jsonl_is_what_the_generator_writes_and_is_well_formed():
    cases = run.load_questions(routing.ROUTING_QUESTIONS)
    assert cases == gen_routing.rows()  # run gen_routing.py after editing the cases
    assert len(cases) == 60 and len({c["id"] for c in cases}) == 60
    counts = {cat: sum(c["category"] == cat for c in cases) for cat in routing.CATEGORIES}
    assert counts == {"은어·줄임말": 15, "모호·생략": 8, "지난 공지(archive)": 8, "학과 게시판 찾고 읽기": 7, "복합 의도": 7,
                      "일정·공지·규정 구분": 7, "없는 것·수집 안 됨": 5, "개인·공개 혼동": 3}
    pc_tools = _server_tools()
    bridge_tools = set(routing.PC_TO_BRIDGE.values()) | {"latest_notices", "get_notice"}
    known_expect = {"archived_year", "result_title_contains", "search_category_contains", "no_read", "read_ok"}
    for c in cases:
        assert all(k in c for k in REQUIRED), c["id"]
        assert c["first_tools"]["pc"] and set(c["first_tools"]["pc"]) <= pc_tools, c["id"]
        assert set(c["first_tools"]["bridge"]) <= bridge_tools, c["id"]
        assert set(c["expected_tools"]) <= pc_tools, c["id"]
        for i in c["intents"]:
            assert set(i["pc"]) <= pc_tools and set(i["bridge"]) <= bridge_tools, (c["id"], i)
        assert set(c["forbid_first"]) <= pc_tools | bridge_tools, c["id"]
        assert not set(c["forbid_first"]) & set(c["first_tools"]["pc"] + c["first_tools"]["bridge"]), c["id"]
        assert set(c["expect"]) <= known_expect, c["id"]
        assert c["intents"] or c.get("allow_no_tool"), c["id"]
    assert sum(c["judge"] for c in cases) == 25
    assert all(c["judge"] for c in cases if c["category"] in ("지난 공지(archive)", "복합 의도", "학과 게시판 찾고 읽기"))
    no_read = [c["id"] for c in cases if c["expect"].get("no_read")]
    assert {"rt-db-06", "rt-db-07"} <= set(no_read)


def test_dry_run_estimates_cost_without_the_api(monkeypatch, capsys, tmp_path):
    ledger = SimpleNamespace(remaining=lambda budget, pipeline: 13.0, spent=lambda pipeline=None: 0.0)
    monkeypatch.setattr(llm, "ledger", lambda: ledger)
    monkeypatch.setattr(llm, "client", lambda: pytest.fail("a dry run must not build an API client"))
    monkeypatch.setattr(harness, "build_toolset", lambda *a, **k: pytest.fail("a dry run must not build tools"))
    args = run.parse_args(["--grade", "routing", "--questions", str(routing.ROUTING_QUESTIONS), "--dry-run",
                           "--out", str(tmp_path)])
    assert asyncio.run(run.main(args)) == 0
    est = json.loads(capsys.readouterr().out)
    assert est["cases"] == 60 and est["judged"] == 25
    assert est["total_one_surface_usd"] == pytest.approx(60 * est["per_case_answer_usd"] + 25 * est["per_case_judge_usd"],
                                                         abs=0.01)
    assert est["usable_usd"] == pytest.approx(13.0 - llm.MIN_LEFT_USD - 10.0) and "warning" in est  # round-1 reserve


# --- recorded public API ----------------------------------------------------------------------------------

def test_public_api_records_then_replays_without_the_network(tmp_path, monkeypatch):
    recording = tmp_path / "rec" / "public.json"
    api = harness._eval_public_api(gap_s=0, mode="record", recording=recording)
    live = []

    async def fake_get(self, path, params):
        live.append(params)
        if params.get("category") == "수학과":
            raise pa.UnknownCategory("'수학과'는 없는 공지 분류입니다.")
        return {"notices": [ROW]}

    monkeypatch.setattr(pa.PublicApi, "_get", fake_get)

    async def record():
        assert await api.notices(query="운해") == [ROW]
        with pytest.raises(pa.UnknownCategory):
            await api.notices(category="수학과")
        await api.aclose()

    asyncio.run(record())
    saved = json.loads(recording.read_text(encoding="utf-8"))
    assert sorted(v.get("raise", "data") for v in saved.values()) == ["UnknownCategory", "data"]

    replay = harness._eval_public_api(mode="replay", recording=recording)
    assert replay.configured

    async def again():
        assert await replay.notices(query="운해") == [ROW]
        with pytest.raises(pa.UnknownCategory):
            await replay.notices(category="수학과")
        with pytest.raises(pa.PublicUnavailable, match=harness.REPLAY_MISS):
            await replay.notices(query="국장")
        await replay.aclose()

    asyncio.run(again())
    assert len(live) == 2 and replay.misses == 1 and replay.requests == 0  # replay never reached _get
    with pytest.raises(ValueError):
        harness._eval_public_api(mode="replay", recording=None)


# --- the agent loop records turns and rows ----------------------------------------------------------------

def test_answer_records_turn_and_row_count(monkeypatch):
    """Two parallel calls in turn 0, one in turn 1; school_notices' rows are counted from its JSON."""
    calls = []

    class Tools:
        definitions: tuple = ()

        async def call(self, name, args):
            calls.append(name)
            text = json.dumps({"notices": [ROW] if args.get("query") == "운해" else []}, ensure_ascii=False)
            return harness.ToolResult([{"type": "text", "text": text}], False, 0.0)

    def use(i, name, args):
        return SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=args)

    usage = SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    responses = [
        SimpleNamespace(content=[use(1, "school_notices", {"query": "운해 장학금"}), use(2, "school_guide", {"question": "운해"})],
                        stop_reason="tool_use", usage=usage, model=llm.MODEL),
        SimpleNamespace(content=[use(3, "school_notices", {"query": "운해"})], stop_reason="tool_use", usage=usage,
                        model=llm.MODEL),
        SimpleNamespace(content=[SimpleNamespace(type="text", text="2025-03-04 공지")], stop_reason="end_turn",
                        usage=usage, model=llm.MODEL),
    ]

    async def create(api, **params):
        return responses.pop(0)

    monkeypatch.setattr(llm, "create", create)
    monkeypatch.setattr(llm, "cost", lambda usage: 0.0)
    monkeypatch.setattr(harness, "system_prompt", lambda: "s")
    out = asyncio.run(harness.answer(None, Tools(), "운해 작년", max_turns=routing.MAX_TURNS))
    recorded = [(c["name"], c["turn"], c.get("rows")) for c in out["tool_calls"]]
    assert recorded == [("school_notices", 0, 0), ("school_guide", 0, None), ("school_notices", 1, 1)]
    g = routing.score_case(_case(first_tools={"pc": ["school_notices", "school_guide"]}), out)
    assert g["first_turn"] == ["school_notices", "school_guide"] and g["first_tool_ok"] and g["calls_to_first_hit"] == 3
