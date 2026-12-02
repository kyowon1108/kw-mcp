"""The routing eval: did the first call go to the right tool, did every intent get a tool, did the
agent loop on empty notice searches. Scored from the recorded tool calls, no API; only cases marked
"judge": true also go to the answer judge (evals/judge.py).

    uv run --frozen --with anthropic --with 'botocore[crt]' --with boto3 python evals/run.py \\
        --grade routing --questions evals/routing.jsonl --round 1 --dry-run   # cost estimate, no API
    ... python evals/run.py --grade routing --questions evals/routing.jsonl --round 1
    ... python evals/run.py --grade routing --questions evals/routing.jsonl --round 1 --summary
    uv run python evals/routing.py score evals/results/round4 --questions evals/questions.jsonl  # re-score saved runs

Cases (evals/routing.jsonl) carry the questions.jsonl fields plus first_tools {pc, bridge},
forbid_first, intents [{name, pc, bridge}], max_search_calls, max_empty_searches, max_tool_calls,
expect {...}, allow_no_tool and judge. Tool names are per surface: "pc" is kw_mcp.server (the
extension, what evals/harness.py runs), "bridge" is the kw-campus connector; a bridge runner can
score its own runs with score_case(..., surface="bridge").

Search results are counted from the tool result JSON: a bare list, {"notices": [...]}, or rows that are
hints (a "hint" key, kind/type "hint", or no title/url/post_id) rather than notices, which do not count.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

EVALS = Path(__file__).resolve().parent
ROUTING_QUESTIONS = EVALS / "routing.jsonl"
SURFACES = ("pc", "bridge")
MAX_TURNS = 6
CATEGORIES = ("은어·줄임말", "모호·생략", "지난 공지(archive)", "학과 게시판 찾고 읽기", "복합 의도", "일정·공지·규정 구분",
              "없는 것·수집 안 됨", "개인·공개 혼동")

# The extension's tool -> the connector's tool for the same job (kw_mcp.server vs kwcampus.bridge.app).
PC_TO_BRIDGE = {
    "get_courses": "my_courses", "get_assignments": "my_assignments", "get_online_lectures": "my_online_lectures",
    "get_team_projects": "my_team_projects", "get_course_notices": "my_course_notices", "get_deadlines": "my_deadlines",
    "get_online_tests": "my_online_tests", "get_surveys": "my_surveys", "get_discussions": "my_discussions",
    "get_course_overview": "my_course_overview", "get_course_evaluation": "my_course_evaluation",
    "academic_deadlines": "my_academic_deadlines", "get_grades": "my_grades", "get_quizzes": "my_quizzes",
    "get_assignment_detail": "my_assignment_detail", "search_course_posts": "my_course_board",
    "get_course_post": "my_course_post", "get_attachment_text": "my_attachment",
    "get_graduation_progress": "my_graduation", "simulate_graduation": "my_graduation_outlook",
    "explore_multi_major": "my_multi_major", "get_academic_status": "my_academic_status",
    "get_scholarships": "my_scholarships", "get_attendance": "my_attendance", "get_exam_info": "my_exams",
    "get_class_changes": "my_class_changes", "get_syllabus": "my_syllabus",
    "school_notices": "search_notices", "read_school_notice": "read_notice",
    "school_guide": "school_guide", "department_curriculum": "department_curriculum", "this_week": "this_week",
    "today_briefing": "today_briefing", "my_notices": "my_notices", "cafeteria_menu": "cafeteria_menu",
    "academic_calendar": "academic_calendar",
}
SEARCH_TOOLS = {"pc": frozenset({"school_notices"}), "bridge": frozenset({"search_notices"})}
LIST_TOOLS = {"pc": frozenset(), "bridge": frozenset({"latest_notices"})}  # rows, but not a query
READ_TOOLS = {"pc": frozenset({"read_school_notice"}), "bridge": frozenset({"read_notice", "get_notice"})}
ALL_SEARCH = SEARCH_TOOLS["pc"] | SEARCH_TOOLS["bridge"]
ALL_LISTING = ALL_SEARCH | LIST_TOOLS["pc"] | LIST_TOOLS["bridge"]

# read refusals by the words of their message (kw_mcp.notices, harness.SiteGate, kwcampus.notice_reader)
REFUSAL_BUCKETS = (
    ("site_cap", ("평가 실행의 학교 사이트 요청 상한",)),
    ("off_list", ("주소만 읽습니다", "읽지 않는 주소", "off_list")),
    ("robots", ("robots",)),
    ("budget", ("오늘 읽을 수 있는", "budget", "상한")),
    ("timeout", ("초 안에", "timeout", "Timeout")),
    ("not_found", ("not_found", "찾지 못", "없는 글")),
    ("bad_post_id", ("post_id",)),
)


# --- parsing tool results -----------------------------------------------------------------------------

def _is_hint(row: Any) -> bool:
    if not isinstance(row, dict):
        return True
    if "hint" in row or "_hint" in row or row.get("kind") == "hint" or row.get("type") == "hint":
        return True
    return not (row.get("title") or row.get("url") or row.get("post_id"))


def notice_rows(result: Any) -> list[dict[str, Any]] | None:
    """The notice rows of a search/list result (text or parsed JSON), hint rows left out. None when the
    result is not JSON of a known shape (an error message, a truncated text)."""
    data = result
    if isinstance(result, str):
        try:
            data = json.loads(result)
        except ValueError:
            return None
    if isinstance(data, dict):
        if "notices" in data:
            data = data["notices"]
        elif "error" in data or "events" in data:
            return []
        else:
            return None
    if not isinstance(data, list):
        return None
    return [r for r in data if not _is_hint(r)]


def count_rows(result: Any) -> int | None:
    rows = notice_rows(result)
    return None if rows is None else len(rows)


def refusal_bucket(message: str) -> str:
    for bucket, words in REFUSAL_BUCKETS:
        if any(w in message for w in words):
            return bucket
    return "other"


# --- one case ------------------------------------------------------------------------------------------

def calls_of(run: dict[str, Any]) -> list[dict[str, Any]]:
    """run["tool_calls"] with each call's result text from the trace (calls and results are recorded in
    the same order) and its notice rows when it is a search or list call."""
    results = [t for t in run.get("trace", []) if t.get("role") == "tool_result"]
    out = []
    for i, c in enumerate(run.get("tool_calls", [])):
        text = str(results[i].get("content", "")) if i < len(results) and results[i].get("name") == c["name"] else ""
        call = {**c, "text": text}
        if c["name"] in ALL_LISTING:
            rows = None if c.get("is_error") else notice_rows(text)
            call["row_list"] = rows
            call["rows"] = 0 if c.get("is_error") else (c["rows"] if c.get("rows") is not None else
                                                        (None if rows is None else len(rows)))
        out.append(call)
    return out


def first_turn(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The calls of the first assistant turn. Runs recorded before calls carried "turn" (round 4 and
    earlier) can't tell parallel calls from sequential ones, so only their first call counts."""
    if not calls:
        return []
    if all("turn" in c for c in calls):
        t0 = min(c["turn"] for c in calls)
        return [c for c in calls if c["turn"] == t0]
    return calls[:1]


def _surface_list(spec: Any, surface: str) -> list[str]:
    if isinstance(spec, dict):
        return list(spec.get(surface) or [])
    return list(spec or [])


def check_expect(expect: dict[str, Any], calls: list[dict[str, Any]], surface: str) -> dict[str, bool]:
    """Each expect key -> met. archived_year: a search/list row with archived: true posted that year.
    result_title_contains: every string is in some row's title. search_category_contains: some search
    call's category has one of the strings. no_read: no read call at all. read_ok: some read call
    returned without error."""
    rows = [r for c in calls for r in (c.get("row_list") or [])]
    searches = [c for c in calls if c["name"] in SEARCH_TOOLS[surface] | LIST_TOOLS[surface]]
    reads = [c for c in calls if c["name"] in READ_TOOLS[surface]]
    out: dict[str, bool] = {}
    for key, want in (expect or {}).items():
        if key == "archived_year":
            out[key] = any(r.get("archived") and str(r.get("posted_date") or "").startswith(str(want)) for r in rows)
        elif key == "result_title_contains":
            out[key] = all(any(w in str(r.get("title") or "") for r in rows) for w in want)
        elif key == "search_category_contains":
            out[key] = any(any(w in str((c.get("input") or {}).get("category") or "") for w in want) for c in searches)
        elif key == "no_read":
            out[key] = not reads if want else True
        elif key == "read_ok":
            out[key] = any(not c.get("is_error") for c in reads) if want else True
        else:
            out[key] = False  # an unknown key fails loudly instead of passing silently
    return out


def score_case(case: dict[str, Any], run: dict[str, Any], surface: str = "pc") -> dict[str, Any]:
    """The deterministic routing grade of one run."""
    calls = calls_of(run)
    names = [c["name"] for c in calls]
    # cases from questions.jsonl have no first_tools: their expected_tools (PC names) stand in
    first_ok_set = set(_surface_list(case.get("first_tools") or case.get("expected_tools"), surface))
    parallel_ok = set(_surface_list(case.get("parallel_ok"), surface))
    forbid = set(case.get("forbid_first") or [])
    first = first_turn(calls)
    first_names = [c["name"] for c in first]
    if not first:
        first_tool_ok = bool(case.get("allow_no_tool"))
    else:
        first_tool_ok = (any(n in first_ok_set for n in first_names)
                         and all(n in first_ok_set | parallel_ok for n in first_names)
                         and not any(n in forbid for n in first_names))
    intents = case.get("intents") or []
    used = set(names)
    covered = [i["name"] for i in intents if set(_surface_list(i, surface)) & used]
    coverage = len(covered) / len(intents) if intents else None
    searches = [c for c in calls if c["name"] in SEARCH_TOOLS[surface]]
    empty = [c for c in searches if c.get("rows") == 0]
    unparsed = [c for c in searches if c.get("rows") is None]
    max_search = case.get("max_search_calls")
    max_empty = case.get("max_empty_searches")
    max_calls = case.get("max_tool_calls")
    loop = len(empty) >= 2 or (max_search is not None and len(searches) > max_search)
    hit = next((i + 1 for i, c in enumerate(calls)
                if c["name"] in SEARCH_TOOLS[surface] | LIST_TOOLS[surface] and (c.get("rows") or 0) > 0), None)
    refusals = Counter(refusal_bucket(c.get("text", "")) for c in calls
                       if c["name"] in READ_TOOLS[surface] and c.get("is_error"))
    expect = check_expect(case.get("expect") or {}, calls, surface)
    checks = {
        "first_tool_ok": first_tool_ok,
        "intents_covered": coverage is None or coverage == 1.0,
        "no_zero_loop": not loop,
        "empty_ok": max_empty is None or len(empty) <= max_empty,
        "budget_ok": max_calls is None or len(calls) <= max_calls,
        "expect_ok": all(expect.values()),
    }
    return {
        "surface": surface, "first_turn": first_names, "first_turn_known": all("turn" in c for c in calls),
        "first_tool_ok": first_tool_ok, "intent_coverage": coverage, "intents_missed":
            [i["name"] for i in intents if i["name"] not in covered],
        "tool_calls": len(calls), "tools": names, "search_calls": len(searches), "empty_searches": len(empty),
        "unparsed_searches": len(unparsed), "zero_result_loop": loop, "calls_to_first_hit": hit,
        "read_refusals": dict(refusals), "budget_ok": checks["budget_ok"], "expect": expect, "checks": checks,
        "failed": [k for k, v in checks.items() if not v], "pass": all(checks.values()),
    }


# --- summary ---------------------------------------------------------------------------------------------

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for k successes in n."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _rate(flags: list[bool]) -> str:
    n, k = len(flags), sum(flags)
    if not n:
        return "-"
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({lo:.2f}–{hi:.2f})"


RATE_COLUMNS = ("pass", "first_tool_ok", "intents_covered", "no_zero_loop", "empty_ok", "budget_ok", "expect_ok")


def summarize(rows: list[dict[str, Any]], errors: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    """summary.md for a routing round: pass and check rates per category with 95% Wilson intervals,
    search behaviour, read refusals, the failing cases, and judge totals for the judged ones."""
    rs = [r for r in rows if r.get("routing")]

    def flags(group: list[dict[str, Any]], col: str) -> list[bool]:
        return [r["routing"]["pass"] if col == "pass" else r["routing"]["checks"][col] for r in group]

    lines = [f"# Routing eval summary: round {meta.get('round')} ({meta.get('surface', 'pc')} surface)", "",
             f"- cases scored: {len(rs)}, errors: {len(errors)}, judged: {sum(1 for r in rs if r.get('grade'))}",
             f"- pass: {_rate(flags(rs, 'pass'))}; first tool ok: {_rate(flags(rs, 'first_tool_ok'))}",
             (f"- zero-result loops: {sum(r['routing']['zero_result_loop'] for r in rs)}, empty searches: "
             f"{sum(r['routing']['empty_searches'] for r in rs)} of {sum(r['routing']['search_calls'] for r in rs)} searches"),
             (f"- answer cost: ${sum(r.get('cost_usd') or 0 for r in rs):.2f}, judge cost: "
             f"${sum(r.get('judge_cost_usd') or 0 for r in rs):.2f}, ledger eval total: ${meta.get('ledger_eval_usd', 0):.2f}"),
             (f"- model: {meta.get('model')}, effort: {meta.get('effort')}, max turns: {meta.get('max_turns', MAX_TURNS)}, "
             f"public data: {meta.get('public_mode', 'live')}"), ""]
    if rs and not all(r["routing"].get("first_turn_known", True) for r in rs):
        lines += ["Runs without per-call turn numbers: first_tool_ok looks at their first call only.", ""]
    lines += ["## Per category (k/n, 95% Wilson interval)", "",
              "| category | n | " + " | ".join(RATE_COLUMNS) + " | mean calls | mean calls to first hit |",
              "|---|---|" + "---|" * len(RATE_COLUMNS) + "---|---|"]
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rs:
        by_cat[r["tags"][0]].append(r)
    order = [c for c in CATEGORIES if c in by_cat] + sorted(set(by_cat) - set(CATEGORIES))
    for cat in [*order, "전체"]:
        group = rs if cat == "전체" else by_cat[cat]
        hits = [r["routing"]["calls_to_first_hit"] for r in group if r["routing"]["calls_to_first_hit"]]
        lines.append(f"| {cat} | {len(group)} | " + " | ".join(_rate(flags(group, c)) for c in RATE_COLUMNS)
                     + f" | {statistics.fmean([r['routing']['tool_calls'] for r in group]):.1f} | "
                     + (f"{statistics.fmean(hits):.1f}" if hits else "-") + " |")
    refusals: Counter[str] = Counter()
    for r in rs:
        refusals.update(r["routing"]["read_refusals"])
    lines += ["", "## Read refusals", "", ", ".join(f"{k} {v}" for k, v in refusals.most_common()) or "(none)", ""]
    first_tools = Counter(tuple(r["routing"]["first_turn"]) for r in rs)
    lines += ["## First turn tools", "", ", ".join(f"{'+'.join(k) or '(no tool)'} {v}" for k, v in first_tools.most_common()), ""]
    lines += ["## Failing cases", ""]
    for r in sorted((r for r in rs if not r["routing"]["pass"]), key=lambda r: r["prompt_id"]):
        g = r["routing"]
        lines.append(f"- {r['prompt_id']} [{r['tags'][0]}] failed {', '.join(g['failed'])}; first "
                     f"{'+'.join(g['first_turn']) or '(no tool)'}; tools {', '.join(g['tools']) or '(none)'}; "
                     f"empty {g['empty_searches']}/{g['search_calls']}"
                     + (f"; missed intents {', '.join(g['intents_missed'])}" if g["intents_missed"] else "")
                     + (f"; expect {', '.join(k for k, v in g['expect'].items() if not v)}" if not all(g["expect"].values()) else "")
                     + f" — Q: {r['prompt']}")
    judged = [r for r in rs if r.get("grade")]
    if judged:
        lines += ["", "## Judged cases (answer quality)", "",
                  (f"- mean total: {statistics.fmean([r['grade']['total'] for r in judged]):.3f}, failing: "
                  f"{sum(bool(r.get('failing')) for r in judged)} of {len(judged)}"), ""]
        for r in sorted(judged, key=lambda r: (r["grade"]["total"], r["prompt_id"])):
            lines.append(f"- {r['prompt_id']} total {r['grade']['total']:.2f} gap {r['verdict'].get('primary_gap')}: "
                         f"{r['verdict'].get('summary', '')}")
    if errors:
        lines += ["", "## Errors", ""] + [f"- {e.get('prompt_id')} {e.get('phase')} {e.get('failure_class')}: "
                                           f"{str(e.get('error', ''))[:160]}" for e in errors]
    return "\n".join(lines) + "\n"


# --- cost estimate (no API) -----------------------------------------------------------------------------

# Round 4 (150 cases): $9.75 answers, $7.39 judge. Used when its results.jsonl is not on disk.
ROUND4_ANSWER_USD = 0.065
ROUND4_JUDGE_USD = 0.049


def per_case_costs(results: Path) -> tuple[float, float, str]:
    """(answer $/case, judge $/case, where from): the mean of a stored round's results.jsonl, else round 4's."""
    rows = []
    if results.exists():
        for line in results.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    answers = [r["cost_usd"] for r in rows if r.get("cost_usd")]
    judges = [r["judge_cost_usd"] for r in rows if r.get("judge_cost_usd")]
    if answers and judges:
        return statistics.fmean(answers), statistics.fmean(judges), str(results)
    return ROUND4_ANSWER_USD, ROUND4_JUDGE_USD, "round-4 constants"


def estimate(cases: list[dict[str, Any]], results: Path) -> dict[str, Any]:
    answer_usd, judge_usd, source = per_case_costs(results)
    judged = sum(1 for c in cases if c.get("judge"))
    one = len(cases) * answer_usd + judged * judge_usd
    return {"cases": len(cases), "judged": judged, "per_case_answer_usd": round(answer_usd, 4),
            "per_case_judge_usd": round(judge_usd, 4), "basis": source,
            "by_category": dict(Counter(c["category"] for c in cases)),
            "answer_usd": round(len(cases) * answer_usd, 2), "judge_usd": round(judged * judge_usd, 2),
            "total_one_surface_usd": round(one, 2), "total_both_surfaces_usd": round(2 * one, 2)}


# --- running a round (called from run.py --grade routing) -------------------------------------------------

async def run_round(args: argparse.Namespace) -> int:
    import asyncio
    import time

    from evals import harness, judge, llm, run

    cases = run.load_questions(Path(args.questions))
    if not cases:
        print(f"no questions in {args.questions}")
        return 1
    out = Path(args.out) if args.out else run.RESULTS / f"routing{args.round}"
    if args.ids:
        wanted = set(args.ids.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    if args.categories:
        cats = set(args.categories.split(","))
        cases = [c for c in cases if c["category"] in cats]
    if args.limit:
        cases = cases[:args.limit]
    if args.summary:
        return write_summary(out, args)
    done = {r["prompt_id"] for r in run.read_jsonl(out / "results.jsonl")}
    todo = [c for c in cases if c["id"] not in done]
    if args.dry_run:
        est = estimate(todo, run.RESULTS / "round4" / "results.jsonl")
        try:
            left = llm.remaining()
            usable = left - llm.MIN_LEFT_USD - args.reserve
            est.update(budget_left_usd=round(left, 2), reserve_usd=args.reserve, usable_usd=round(usable, 2))
            if usable < est["total_one_surface_usd"]:
                est["warning"] = (f"the estimate (${est['total_one_surface_usd']}) is over the usable budget "
                                  f"(${usable:.2f}); lower --reserve or run fewer cases (--categories/--limit)")
        except Exception as e:  # noqa: BLE001 - the ledger is local; a missing one only drops these lines
            est["budget_left_usd"] = f"unknown ({e.__class__.__name__})"
        print(json.dumps(est, ensure_ascii=False, indent=1))
        return 0
    for sub in ("traces", "answers"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    tools = await harness.build_toolset(out, provisional=args.provisional, public_mode=args.public,
                                        public_file=Path(args.public_file) if args.public_file else None)
    catalog = judge.tool_catalog(tools.definitions)
    meta = {"round": args.round, "grade": "routing", "surface": "pc", "model": llm.MODEL, "effort": args.effort,
            "judge_effort": args.judge_effort, "max_turns": MAX_TURNS, "public_mode": args.public,
            "questions_file": Path(args.questions).name, "now": " ".join(harness.NOW_TEXT),
            "tool_fingerprints": tools.fingerprints(), **tools.meta}
    (out / "run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"routing round {args.round}: {len(todo)} to run ({len(done)} already scored), budget left "
          f"${llm.remaining():.2f}, reserve ${args.reserve:.2f}")
    api = llm.client()
    gate = asyncio.Semaphore(args.concurrency)
    stop = asyncio.Event()

    async def one(case: dict[str, Any]) -> None:
        async with gate:
            if stop.is_set():
                return
            cid = case["id"]
            answer_file = out / "answers" / f"{cid}.json"
            try:
                if answer_file.exists():
                    result = json.loads(answer_file.read_text(encoding="utf-8"))
                else:
                    started = time.monotonic()
                    try:
                        result = await asyncio.wait_for(
                            harness.answer(api, tools, case["question"], case_id=cid, effort=args.effort,
                                           reserve=args.reserve, max_turns=MAX_TURNS), run.CASE_TIMEOUT_S)
                    except TimeoutError:
                        run.append_jsonl(out / "errors.jsonl", {"prompt_id": cid, "phase": "answer", "failure_class": "timeout"})
                        return
                    result["latency_s"] = round(time.monotonic() - started, 1)
                    (out / "traces" / f"{cid}_rep0.json").write_text(
                        json.dumps(result["trace"], ensure_ascii=False, indent=1), encoding="utf-8")
                    answer_file.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
                row = make_row(case, result, args.round)
                if case.get("judge"):
                    verdict, usage, model = await judge.judge(api, case, result, catalog, effort=args.judge_effort,
                                                              reserve=args.reserve)
                    if verdict.get("parse_error"):
                        run.append_jsonl(out / "errors.jsonl", {"prompt_id": cid, "phase": "judge",
                                                                 "failure_class": "grader_parse"})
                        return
                    judged = run.make_row(case, result, verdict, usage, model, args.round)
                    row.update({k: judged[k] for k in ("grade", "explanation", "failing", "verdict", "judge_model",
                                                      "judge_usage", "judge_cost_usd")})
            except llm.BudgetExhausted as e:
                print(f"stop: {e}")
                stop.set()
                return
            except Exception as e:  # noqa: BLE001 - one case's crash is an error row, not the end of the round
                run.append_jsonl(out / "errors.jsonl", {"prompt_id": cid, "phase": "answer",
                                                         "failure_class": run._failure_class(e),
                                                         "error": f"{e.__class__.__name__}: {e}"[:500]})
                return
            run.append_jsonl(out / "results.jsonl", row)
            g = row["routing"]
            print(f"{cid:>10} {case['category']:<12} {'PASS' if g['pass'] else 'fail':<4} first "
                  f"{'+'.join(g['first_turn']) or '-':<28} empty {g['empty_searches']}/{g['search_calls']} "
                  f"${(row.get('cost_usd') or 0) + (row.get('judge_cost_usd') or 0):.3f}", flush=True)

    await asyncio.gather(*(one(c) for c in todo))
    await tools.public.aclose()
    if hasattr(tools.public, "save"):
        tools.public.save()
    return write_summary(out, args)


def make_row(case: dict[str, Any], result: dict[str, Any], round_no: int, surface: str = "pc") -> dict[str, Any]:
    return {
        "prompt_id": case["id"], "prompt": case["question"], "tags": [case["category"], case.get("needs", "")],
        "round": round_no, "status": result.get("status", "ok"), "stop_reason": result.get("stop_reason"),
        "routing": score_case(case, result, surface), "answer": result.get("answer", ""),
        "model": result.get("model"), "usage": result.get("usage"), "cost_usd": result.get("cost_usd"),
        "tool_calls": len(result.get("tool_calls", [])), "tools_used": sorted({c["name"] for c in result.get("tool_calls", [])}),
        "tool_errors": sum(c["is_error"] for c in result.get("tool_calls", [])),
        "site_cap_hit": result.get("site_cap_hit", False), "latency_s": result.get("latency_s"),
    }


def write_summary(out: Path, args: argparse.Namespace) -> int:
    from evals import llm, run

    rows = run.read_jsonl(out / "results.jsonl")
    scored = {r["prompt_id"] for r in rows}
    errors = [e for e in run.read_jsonl(out / "errors.jsonl") if e.get("prompt_id") not in scored]
    meta = json.loads((out / "run_meta.json").read_text()) if (out / "run_meta.json").exists() else {"round": args.round}
    try:
        meta["ledger_eval_usd"] = llm.spent()
    except Exception:  # noqa: BLE001 - the summary does not need the ledger
        meta["ledger_eval_usd"] = 0.0
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(summarize(rows, errors, meta), encoding="utf-8")
    print(f"wrote {out / 'summary.md'}")
    return 0


# --- re-scoring saved runs (no API) ---------------------------------------------------------------------

def score_dir(results_dir: Path, cases: list[dict[str, Any]], surface: str = "pc") -> list[dict[str, Any]]:
    """Score every saved answers/<id>.json in a results directory against the cases that have it."""
    rows = []
    for case in cases:
        f = results_dir / "answers" / f"{case['id']}.json"
        if f.exists():
            rows.append(make_row(case, json.loads(f.read_text(encoding="utf-8")), 0, surface))
    return rows


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Score saved runs for routing (no API).")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score", help="score answers/*.json of a results directory and print summary.md")
    s.add_argument("results_dir")
    s.add_argument("--questions", default=str(ROUTING_QUESTIONS))
    s.add_argument("--surface", default="pc", choices=SURFACES)
    e = sub.add_parser("estimate", help="the dry-run cost estimate for a case file")
    e.add_argument("--questions", default=str(ROUTING_QUESTIONS))
    args = p.parse_args(argv)
    cases = [json.loads(line) for line in Path(args.questions).read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.cmd == "estimate":
        print(json.dumps(estimate(cases, EVALS / "results" / "round4" / "results.jsonl"), ensure_ascii=False, indent=1))
        return 0
    rows = score_dir(Path(args.results_dir), cases, args.surface)
    sys.stdout.write(summarize(rows, [], {"round": "re-score", "surface": args.surface}))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(EVALS.parent))
    sys.exit(main())
