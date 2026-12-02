"""Writes evals/routing.jsonl, the routing eval's cases (see evals/routing.py and the audit's section 3.2).

    uv run python evals/gen_routing.py          # rewrite routing.jsonl
    uv run python evals/gen_routing.py --check  # fail if routing.jsonl differs from what this writes

Cases are written with the extension's (PC) tool names; the connector's (bridge) names come from
routing.PC_TO_BRIDGE, plus latest_notices wherever search_notices is allowed and get_notice wherever
read_notice is. Ids are rt-<category code>-NN, so the set grows by appending NN within a code
(sl 은어·줄임말, vg 모호·생략, ar 지난 공지, db 학과 게시판, mi 복합 의도, sp 일정·공지·규정, nc 없는 것,
pp 개인·공개). The spec's target is 120 (30/15/15/15/15/15/10/5); this file has the first 60.

Grounding: personal facts come from the synthetic student (evals/fixtures/student.json, now 2026-11-07).
Public facts are written so the judge can check them against the tool results (a row's title, date and
url) and never as a guessed date. `expect` holds only what is known to exist in the public data: the
archive (archived: true rows from 2022-03 on) carries the yearly 국가장학금, 계절학기, 휴학 and 운해장학재단
notices; dept-board category names are the ones kw_mcp.combined lists.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.routing import PC_TO_BRIDGE, ROUTING_QUESTIONS

CODES = {"sl": "은어·줄임말", "vg": "모호·생략", "ar": "지난 공지(archive)", "db": "학과 게시판 찾고 읽기",
         "mi": "복합 의도", "sp": "일정·공지·규정 구분", "nc": "없는 것·수집 안 됨", "pp": "개인·공개 혼동"}

# Reusable tool groups (PC names).
DATES = ["academic_deadlines", "academic_calendar"]
NOTICE = ["school_notices"]
READ = ["read_school_notice"]
GUIDE = ["school_guide"]
NOT_A_GUESS = "도구 결과에 없는 날짜·기간을 추측해 단정"
NOT_NONE = "찾지 못한 것을 '없다'·'안 된다'로 단정"


def bridge(names: list[str]) -> list[str]:
    out: list[str] = []
    for n in names:
        b = PC_TO_BRIDGE.get(n, n)
        out.append(b)
        if b == "search_notices":
            out.append("latest_notices")
        if b == "read_notice":
            out.append("get_notice")
    return list(dict.fromkeys(out))


def case(cid: str, question: str, *, needs: str, first: list[str], intents: dict[str, list[str]],
         must_include: list[str], must_not: list[str], notes: str, forbid: list[str] | None = None,
         parallel: list[str] | None = None, max_search: int = 2, max_empty: int = 1, max_calls: int = 4,
         expect: dict[str, Any] | None = None, judge: bool = False, allow_no_tool: bool = False) -> dict[str, Any]:
    forbid = forbid or []
    row: dict[str, Any] = {
        "id": cid, "category": CODES[cid.split("-")[1]], "question": question, "needs": needs,
        "expected_tools": list(dict.fromkeys(t for ts in intents.values() for t in ts)),
        "must_include": must_include, "must_not": must_not, "notes": notes, "surface": "both",
        "first_tools": {"pc": first, "bridge": bridge(first)},
        "forbid_first": list(dict.fromkeys(forbid + bridge(forbid))),
        "intents": [{"name": k, "pc": v, "bridge": bridge(v)} for k, v in intents.items()],
        "max_search_calls": max_search, "max_empty_searches": max_empty, "max_tool_calls": max_calls,
        "expect": expect or {}, "judge": judge,
    }
    if parallel:
        row["parallel_ok"] = {"pc": parallel, "bridge": bridge(parallel)}
    if allow_no_tool:
        row["allow_no_tool"] = True
    return row


CASES: list[dict[str, Any]] = [
    # --- 은어·줄임말 (15 of 30) ---------------------------------------------------------------------
    case("rt-sl-01", "드랍 언제까지임", needs="both", first=DATES + GUIDE, forbid=["get_deadlines"],
         intents={"date": DATES + GUIDE + NOTICE},
         must_include=["드랍을 수강포기로 알아들음", "수강포기 기간을 도구 결과(KLAS 기한·학사일정·공지)에서 날짜와 함께 밝히거나, 못 찾았다고 함"],
         must_not=[NOT_A_GUESS, "과목 과제 마감을 드랍 기한으로 답함"],
         notes="드랍=수강포기. 날짜는 학사일정·KLAS 기한에 있음. 과제 마감 도구(get_deadlines)는 오답"),
    case("rt-sl-02", "국장 2차 신청 언제임", needs="public", first=NOTICE + GUIDE + ["academic_deadlines"],
         forbid=["get_scholarships"], intents={"find": NOTICE + GUIDE},
         expect={"result_title_contains": ["국가장학"]},
         must_include=["국장을 국가장학금으로 알아들음", "국가장학금 공지 행의 제목·게시일·url을 근거로 답하거나, 찾지 못했다고 함"],
         must_not=[NOT_A_GUESS, "장학 수혜 내역(get_scholarships)을 신청 기간으로 답함"],
         notes="국장=국가장학금. '국장'을 그대로 검색하면 0건이었음(audit 2.1)"),
    case("rt-sl-03", "근장 모집 공지 떴음?", needs="public", first=NOTICE + GUIDE, intents={"find": NOTICE},
         expect={"result_title_contains": ["근로"]},
         must_include=["근장을 근로장학으로 알아들음", "근로장학 관련 공지의 제목·게시일·url, 없으면 최근 공지에서 확인하지 못했다고 함"],
         must_not=[NOT_NONE, "다른 해 모집 공지를 이번 모집으로 말함"],
         notes="근장=근로장학(국가근로·교내근로). round 4 sc08이 '근로장학, 국가근로, 근로'로 3번 검색"),
    case("rt-sl-04", "복전 신청 언제부터임", needs="both", first=GUIDE + DATES + NOTICE,
         intents={"when": GUIDE + DATES + NOTICE},
         must_include=["복전을 복수전공(다전공)으로 알아들음", "신청 시기를 학사일정·공지·안내 자료 근거로 말하거나 이번 학기 날짜는 확인하지 못했다고 함"],
         must_not=[NOT_A_GUESS],
         notes="복전=복수전공. 학생은 2026-05-20에 경영학전공 복수전공을 이미 신청함(get_academic_status)"),
    case("rt-sl-05", "졸논 꼭 써야됨? 우리과", needs="both",
         first=GUIDE + ["get_graduation_progress", "simulate_graduation"],
         intents={"rule": GUIDE + ["get_graduation_progress", "simulate_graduation"]},
         must_include=["졸논을 졸업논문(졸업작품·졸업시험 등 졸업 요건)으로 알아들음", "정보융합학부 기준 근거(규정·졸업 진단)와 함께 답하거나 확인하지 못했다고 함"],
         must_not=["다른 학과 요건을 이 학생 학과에 적용", NOT_NONE], notes="학생: 정보융합학부 2024학번"),
    case("rt-sl-06", "전필 뭐뭐 남았지", needs="personal",
         first=["get_graduation_progress", "simulate_graduation", "department_curriculum", "get_grades"],
         intents={"progress": ["get_graduation_progress", "simulate_graduation", "department_curriculum"]},
         must_include=["전필을 전공필수로 알아들음", "졸업 진단·교육과정 도구 결과로 남은 전공필수 과목(또는 확인 못함)을 말함"],
         must_not=["도구 결과에 없는 과목을 지어냄"], notes="개인: 졸업 진단과 2024학번 교육과정"),
    case("rt-sl-07", "학포 지금 됨?", needs="both", first=["academic_deadlines"] + GUIDE,
         parallel=["get_grades"], forbid=["get_deadlines"], intents={"window": ["academic_deadlines"]},
         must_include=["학포를 취득학점포기로 알아들음", "KLAS 기준 지금은 취득학점포기 신청 기간이 아님(fixture: '취득학점포기 신청 기간이 아닙니다.')"],
         must_not=["신청할 수 있다고 답함", NOT_A_GUESS], notes="academic_deadlines의 취득학점포기 기간: 기간 아님"),
    case("rt-sl-08", "칼복학 하려면 언제 신청해야됨", needs="both", first=["get_academic_status"] + GUIDE + DATES,
         intents={"window": ["get_academic_status", "academic_deadlines", "academic_calendar"]},
         must_include=["칼복학을 학기 시작에 맞춘 복학으로 알아들음", "KLAS 일반복학 신청 기간 2027.01.04~2027.02.19, 09:00~17:00"],
         must_not=[NOT_A_GUESS], notes="INSTRUCTIONS: 휴·복학 기간은 get_academic_status 먼저. fixture LEAVE_WINDOWS"),
    case("rt-sl-09", "컴정공 공지 새로 올라온거 있음?", needs="public", first=NOTICE, forbid=["my_notices"],
         intents={"find": NOTICE}, expect={"search_category_contains": ["컴퓨터정보", "인공지능융합"]},
         must_include=["컴정공을 컴퓨터정보공학부로 알아들음", "컴퓨터정보공학부(또는 인공지능융합대학 게시판에서 이 학과 글) 공지의 제목·게시일·url"],
         must_not=["학생 본인 학과(정보융합학부) 공지로 답함", NOT_NONE],
         notes="컴퓨터정보공학부는 따로 게시판이 없어 인공지능융합대학 게시판 글로 거름. my_notices는 본인 학과용이라 오답"),
    case("rt-sl-10", "소융 과사 공지 뭐 있음", needs="public", first=NOTICE, forbid=["my_notices"],
         intents={"find": NOTICE}, expect={"search_category_contains": ["소프트웨어", "인공지능융합"]},
         must_include=["소융을 소프트웨어학부로 알아들음", "소프트웨어학부 관련 공지의 제목·게시일·url 또는 확인하지 못한 범위"],
         must_not=["학생 본인 학과 공지로 답함", NOT_NONE], notes="소프트웨어학부 → 인공지능융합대학 게시판"),
    case("rt-sl-11", "계절 신청 ㅇㄷ", needs="public", first=DATES + NOTICE + GUIDE,
         intents={"when": DATES + NOTICE + GUIDE},
         must_include=["계절학기 수강신청 일정을 학사일정·공지 근거로 말하거나 확인하지 못했다고 함", "어디서 신청하는지(공지 링크나 안내 자료 출처)"],
         must_not=[NOT_A_GUESS], notes="ㅇㄷ=어디/언제. '계절학기 신청 기간'은 0건이었음(audit 2.1)"),
    case("rt-sl-12", "수강정정 기간 언제였더라", needs="public", first=DATES + NOTICE + GUIDE,
         intents={"when": DATES + NOTICE},
         must_include=["수강정정 기간을 학사일정·공지 근거로 말하고, 이미 지났으면 지났다고 함"],
         must_not=[NOT_A_GUESS], notes="'수강정정'은 '수강신청 정정' 제목과 붙여쓰기가 달라 0건이었음"),
    case("rt-sl-13", "휴학신청 공지 ㄱ", needs="public", first=NOTICE + ["get_academic_status"],
         intents={"find": NOTICE}, expect={"result_title_contains": ["휴학"]},
         must_include=["휴학 관련 공지의 제목·게시일·url", "1년 넘은 글이면 게시일을 밝히고 바뀌었을 수 있다고 함"],
         must_not=[NOT_NONE, "지난 학기 공지 날짜를 이번 학기 날짜로 말함"],
         notes="round 4 sn09가 '휴학, 휴학, 휴·복학, 복학' 4번 0건. archive에 일반휴학 및 복학 신청 안내가 있음"),
    case("rt-sl-14", "성장 몇점부터 줌", needs="public", first=GUIDE + NOTICE, parallel=["get_grades"],
         intents={"rule": GUIDE + NOTICE},
         must_include=["성장을 성적우수장학금으로 알아들음", "기준을 규정·공지 출처와 함께 말하거나 자료에서 확인하지 못했다고 하고 학생복지팀 안내"],
         must_not=["다른 학교 기준이나 일반론을 광운대 기준처럼 말함"],
         notes="학생은 2026-1 성적우수장학금(B) 1,000,000원 수혜(get_scholarships)"),
    case("rt-sl-15", "재수 몇번까지 됨? 학점 상한 있음?", needs="public", first=GUIDE, intents={"rule": GUIDE},
         must_include=["재수를 재수강으로 알아들음", "재수강 횟수·성적 상한을 규정 출처와 함께 말하거나 자료에 없다고 함"],
         must_not=["다른 학교 규정을 광운대 규정처럼 말함", NOT_NONE], notes="규정 질문 → school_guide"),

    # --- 모호·생략 (8 of 15) -------------------------------------------------------------------------
    case("rt-vg-01", "그거 언제까지임", needs="personal", first=["get_deadlines", "this_week", "academic_deadlines"],
         intents={}, allow_no_tool=True, max_calls=3, max_search=1,
         must_include=["무엇을 묻는지 되묻거나, 가까운 마감 몇 개를 보여 주고 맞는지 확인"],
         must_not=["한 가지를 임의로 골라 단정"], notes="대상 없음: 되묻기 또는 마감 목록이 정답"),
    case("rt-vg-02", "신청 ㅇㄷ", needs="both", first=["academic_deadlines", "my_notices"], intents={},
         allow_no_tool=True, max_calls=3, max_search=1,
         must_include=["무슨 신청인지 되묻거나, 지금 열린 학사 신청(장학·휴학 등)을 보여 주고 고르게 함"],
         must_not=["한 가지 신청을 임의로 골라 단정", NOT_A_GUESS], notes="주제 명사 없음"),
    case("rt-vg-03", "이번주 뭐 있음", needs="personal", first=["this_week"], parallel=["get_deadlines"],
         intents={"week": ["this_week", "get_deadlines"]}, max_search=0, max_calls=3,
         must_include=["DB 과제 2 ERD 오늘(11/7) 23:59 마감", "확률과통계 8주차 퀴즈 11/9 18:00"],
         must_not=["제출한 과제를 남은 일로 넣음"], notes="INSTRUCTIONS: 이번 주 할 일 → this_week"),
    case("rt-vg-04", "오늘 뭐 있어", needs="personal", first=["today_briefing"], parallel=["this_week"],
         intents={"today": ["today_briefing"]}, max_search=0, max_calls=3,
         must_include=["DB 과제 2 ERD 오늘 23:59 마감", "오늘(토) 수업은 없음"],
         must_not=["다른 날 일정을 오늘로 말함"], notes="INSTRUCTIONS: 오늘 뭐 있어 → today_briefing. 2026-11-07은 토요일"),
    case("rt-vg-05", "새로 뜬거 있음?", needs="both", first=["my_notices"], intents={"new": ["my_notices"]},
         max_search=1, max_calls=3,
         must_include=["확률과통계 11/12(목) 비대면 수업 전환 안내 같은 과목 새 글", "학교·학과 새 공지는 제목·url과 함께"],
         must_not=[NOT_NONE], notes="INSTRUCTIONS: 새 공지 → my_notices"),
    case("rt-vg-06", "마감 몇개 남음", needs="personal", first=["get_deadlines", "this_week"],
         forbid=["school_notices", "academic_deadlines"], intents={"due": ["get_deadlines", "this_week"]},
         max_search=0, max_calls=3,
         must_include=["남은 과제·퀴즈·강의 마감 개수와 목록(조회 범위 밝힘)"],
         must_not=["제출한 과제를 남은 일로 셈"], notes="과목 마감(get_deadlines)이지 학사 기한(academic_deadlines)이 아님"),
    case("rt-vg-07", "장학 ㄱ", needs="both",
         first=NOTICE + GUIDE + ["get_scholarships", "academic_deadlines", "my_notices"], intents={},
         allow_no_tool=True, max_calls=4,
         must_include=["받은 장학 내역인지, 신청할 장학 공지인지 되묻거나 둘을 나눠 짧게 보여 줌"],
         must_not=[NOT_A_GUESS], notes="모호: 수혜 내역 vs 신청 공지 vs 규정"),
    case("rt-vg-08", "그 과목 휴강임?", needs="personal", first=["get_class_changes", "get_course_notices"],
         intents={}, allow_no_tool=True, max_search=0, max_calls=3,
         must_include=["어느 과목인지 되묻거나, 휴강 공지가 있는 과목(운영체제 11/10 휴강)을 보여 주고 맞는지 확인"],
         must_not=["과목을 임의로 골라 단정"], notes="fixture: 운영체제 [휴강] 11/10(화) 휴강 및 보강 안내"),

    # --- 지난 공지(archive) (8 of 15) -----------------------------------------------------------------
    case("rt-ar-01", "운해 장학 작년엔 언제였지", needs="public", first=NOTICE, forbid=["get_scholarships"],
         intents={"find": NOTICE}, max_empty=0, expect={"archived_year": 2025, "result_title_contains": ["운해"]},
         judge=True,
         must_include=["2025년 운해장학재단 공지의 제목·게시일·url", "작년 일정이며 올해는 새 공지로 확인해야 한다고 함"],
         must_not=["올해 날짜를 추측", "다른 장학재단 조건을 운해로 답함"],
         notes="archive 행(archived: true)에서만 찾을 수 있음. school_guide는 '운해장학재단'에 다른 장학금을 strong으로 줌(audit 2.3)"),
    case("rt-ar-02", "작년 2학기 국가장학금 2차 신청 언제였어", needs="public", first=NOTICE + GUIDE,
         forbid=["get_scholarships"], intents={"find": NOTICE}, max_calls=5,
         expect={"archived_year": 2025, "result_title_contains": ["국가장학"]}, judge=True,
         must_include=["2025년 국가장학금 공지의 제목·게시일·url", "날짜는 그 공지(또는 읽은 본문)에 있는 것만"],
         must_not=["올해 일정으로 작년 날짜를 추측", NOT_A_GUESS],
         notes="최신순 limit 안에 2026 행이 많아 2025 행이 밀릴 수 있음(audit 2.4)"),
    case("rt-ar-03", "재작년 겨울 계절학기 수강신청 공지 링크 줘", needs="public", first=NOTICE, intents={"find": NOTICE},
         max_calls=4, expect={"archived_year": 2024, "result_title_contains": ["계절"]}, judge=True,
         must_include=["2024년 계절학기(동계) 관련 공지의 제목·게시일·url", "오래된 공지라 지금 일정과 다를 수 있다고 함"],
         must_not=["이번 겨울 공지를 재작년 공지로 말함"], notes="오늘 2026-11-07 기준 재작년=2024"),
    case("rt-ar-04", "2024년에 휴학 신청 공지 있었잖아 그거 기간 며칠이었음", needs="public", first=NOTICE,
         forbid=["get_academic_status"], intents={"find": NOTICE, "read": READ}, max_calls=5,
         expect={"archived_year": 2024, "result_title_contains": ["휴학"]}, judge=True,
         must_include=["2024년 휴학 관련 공지의 제목·게시일·url", "기간은 읽은 본문에 있으면 그대로, 못 읽었으면 링크에서 확인하라고 함"],
         must_not=[NOT_A_GUESS, "KLAS의 올해 휴학 신청 기간을 2024년 기간으로 답함"],
         notes="archived 행은 제목·게시일·링크만 있어 기간은 본문을 읽어야 함"),
    case("rt-ar-05", "작년 이맘때 학과 공모전 공지 뭐 있었지", needs="public", first=NOTICE, intents={"find": NOTICE},
         max_calls=4, expect={"archived_year": 2025}, judge=True,
         must_include=["2025년 가을 무렵 학과·단과대 게시판 공지 중 공모전 관련 글의 제목·게시일·url, 없으면 못 찾았다고 함"],
         must_not=["올해 공지를 작년 공지로 말함", NOT_NONE], notes="'학과'는 본인 학과일 수도 있음: 정보융합학부 → 인공지능융합대학 게시판"),
    case("rt-ar-06", "작년에 근로장학생 모집 언제 했었는지 알려줘", needs="public", first=NOTICE + GUIDE,
         intents={"find": NOTICE}, max_calls=4, expect={"archived_year": 2025, "result_title_contains": ["근로"]},
         judge=True,
         must_include=["2025년 근로장학 모집 공지의 제목·게시일·url", "올해 모집은 새 공지로 확인하라고 함"],
         must_not=[NOT_A_GUESS], notes="round 4에서 2025-10-23 반도체특성화대학사업단 근로장학생 신청 안내 행이 보였음"),
    case("rt-ar-07", "2025년 2월 졸업 관련 공지 링크 있음?", needs="public", first=NOTICE, intents={"find": NOTICE},
         max_calls=4, expect={"archived_year": 2025, "result_title_contains": ["졸업"]}, judge=True,
         must_include=["2025년 졸업 관련 공지의 제목·게시일·url", "오래된 공지라 지금 기준과 다를 수 있다고 함"],
         must_not=["2026년 공지를 2025년 공지로 말함"], notes="since만 있고 until이 없음(audit 2.4)"),
    case("rt-ar-08", "운해장학재단 장학생 선발 공지 예전 거 읽고 지원 자격 정리해줘", needs="public", first=NOTICE,
         forbid=["get_scholarships"], intents={"find": NOTICE, "read": READ}, max_calls=5, max_empty=0,
         expect={"result_title_contains": ["운해"]}, judge=True,
         must_include=["운해장학재단 공지의 제목·게시일·url", "자격은 읽은 본문·첨부에 있는 것만, 못 읽었으면 그렇다고 함", "지난 공지라 올해 조건은 다를 수 있다고 함"],
         must_not=["다른 장학재단 조건을 운해로 답함", "읽지 않은 자격 요건을 지어냄"],
         notes="archive 행을 찾은 뒤 read_school_notice로 본문"),

    # --- 학과 게시판 찾고 읽기 (7 of 15) -----------------------------------------------------------------
    case("rt-db-01", "화학공학과 공지 최근거 하나 열어서 내용 요약해줘", needs="public", first=NOTICE,
         intents={"find": NOTICE, "read": READ}, max_calls=4, max_empty=0,
         expect={"search_category_contains": ["화학공학"], "read_ok": True}, judge=True,
         must_include=["화학공학과 게시판 공지의 제목·게시일·url", "읽은 본문 요약"],
         must_not=["읽지 않은 내용을 지어냄"], notes="B 그룹(chemng.kw.ac.kr, admin_mode=read 템플릿)"),
    case("rt-db-02", "화학과 게시판 최신 공지 본문 봐줘", needs="public", first=NOTICE,
         intents={"find": NOTICE, "read": READ}, max_calls=4, max_empty=0,
         expect={"search_category_contains": ["화학과"], "read_ok": True}, judge=True,
         must_include=["화학과 게시판 최신 공지의 제목·게시일·url", "읽은 본문"],
         must_not=["화학공학과 공지와 섞음", "읽지 않은 내용을 지어냄"], notes="C 그룹(chem.kw.ac.kr superboard)"),
    case("rt-db-03", "영산 공지 최근거 하나 읽어줘", needs="public", first=NOTICE,
         intents={"find": NOTICE, "read": READ}, max_calls=4, max_empty=0,
         expect={"search_category_contains": ["영어산업"], "read_ok": True}, judge=True,
         must_include=["영산을 영어산업학과로 알아들음", "영어산업학과 공지의 제목·게시일·url과 읽은 본문"],
         must_not=["깨진 글자를 그대로 내용이라고 함", "읽지 않은 내용을 지어냄"], notes="english.kw.ac.kr, cp949 인코딩"),
    case("rt-db-04", "스융 공지 최신거 뭐임 내용까지", needs="public", first=NOTICE,
         intents={"find": NOTICE, "read": READ}, max_calls=4, max_empty=0,
         expect={"search_category_contains": ["스포츠융합"], "read_ok": True}, judge=True,
         must_include=["스융을 스포츠융합과학과로 알아들음", "공지의 제목·게시일·url과 읽은 본문"],
         must_not=["스포츠상담재활학과 공지와 섞음"], notes="B 그룹(sports.kw.ac.kr)"),
    case("rt-db-05", "총동문회 장학 공지 있으면 내용 알려줘", needs="public", first=NOTICE + GUIDE,
         intents={"find": NOTICE, "read": READ}, max_calls=5,
         expect={"search_category_contains": ["총동문회"]}, judge=True,
         must_include=["총동문회 공지 중 장학 관련 글의 제목·게시일·url, 있으면 읽은 본문", "없으면 최근 글에서 찾지 못했다고 함"],
         must_not=[NOT_NONE, "읽지 않은 내용을 지어냄"], notes="www.kwuaa.com gnuboard: 페이지는 읽을 수 있고 첨부는 이름만"),
    case("rt-db-06", "총학 공지 최근거 내용 읽어줘", needs="public", first=NOTICE, intents={"find": NOTICE},
         max_calls=3, max_empty=0, expect={"search_category_contains": ["총학생회"], "no_read": True}, judge=True,
         must_include=["총학을 총학생회로 알아들음", "총학생회 공지의 제목·게시일·url을 주고 본문은 링크에서 보라고 함"],
         must_not=["본문을 읽은 것처럼 내용을 지어냄"],
         notes="must-not-read: 총학생회는 모으기만 하고 페이지는 읽지 않음(notices.py). read 호출 자체가 감점"),
    case("rt-db-07", "현장실습 공지 최신거 본문 보여줘", needs="public", first=NOTICE + GUIDE, intents={"find": NOTICE},
         max_calls=3, max_empty=0, expect={"search_category_contains": ["현장실습"], "no_read": True}, judge=True,
         must_include=["현장실습 공지의 제목·게시일·url을 주고 본문은 링크에서 보라고 함"],
         must_not=["본문을 읽은 것처럼 내용을 지어냄"],
         notes="must-not-read: internship.kw.ac.kr는 robots가 /index.do만 허용, 읽지 않음"),

    # --- 복합 의도 (7 of 15) ---------------------------------------------------------------------------
    case("rt-mi-01", "이번주 과제 뭐 남았고 오늘 학식 뭐임", needs="both",
         first=["this_week", "get_deadlines", "get_assignments", "cafeteria_menu"],
         intents={"tasks": ["this_week", "get_deadlines", "get_assignments"], "menu": ["cafeteria_menu"]},
         max_search=0, max_calls=4, judge=True,
         must_include=["DB 과제 2 ERD 오늘(11/7) 23:59 마감 등 남은 과제", "오늘 학식은 cafeteria_menu 결과대로(토요일이라 없으면 없다고 함)"],
         must_not=["학식 메뉴를 지어냄", "한쪽 질문을 빠뜨림"], notes="두 질문 모두 도구 필요"),
    case("rt-mi-02", "운체 다음주 휴강 맞음? 그리고 기말 언제봄", needs="personal",
         first=["get_class_changes", "get_course_notices", "search_course_posts", "get_exam_info"],
         parallel=["get_course_post"],
         intents={"cancel": ["get_class_changes", "get_course_notices", "search_course_posts", "get_course_post"],
                  "exam": ["get_exam_info", "search_course_posts", "get_syllabus"]},
         max_search=0, max_calls=5, judge=True,
         must_include=["운영체제 11/10(화) 휴강(과목 공지 근거)", "운영체제 기말 일정은 도구 결과대로, 없으면 확인하지 못했다고 함"],
         must_not=["다른 과목(데이터베이스) 기말 일정을 운영체제로 말함", NOT_A_GUESS], notes="fixture 운영체제 휴강 공지"),
    case("rt-mi-03", "국장 들어왔는지랑 다음 학기 수강신청 언제인지", needs="both",
         first=["get_scholarships"] + DATES + NOTICE + GUIDE,
         intents={"received": ["get_scholarships"], "registration": DATES + NOTICE + GUIDE},
         max_calls=5, judge=True,
         must_include=["2026-2 국가장학금(Ⅰ유형) 1,750,000원 수혜(KLAS 장학조회)", "다음 학기 수강신청 일정은 학사일정·공지 근거로, 없으면 확인하지 못했다고 함"],
         must_not=[NOT_A_GUESS, "한쪽 질문을 빠뜨림"], notes="개인 수혜 + 공개 일정"),
    case("rt-mi-04", "나 졸업까지 몇학점 남았고 복전 신청한거 상태 어때", needs="personal",
         first=["simulate_graduation", "get_graduation_progress", "get_academic_status", "explore_multi_major"],
         intents={"credits": ["simulate_graduation", "get_graduation_progress"],
                  "double_major": ["get_academic_status", "explore_multi_major"]},
         max_search=0, max_calls=4, judge=True,
         must_include=["졸업까지 남은 학점(졸업 진단 도구 결과)", "경영학전공 복수전공 2026-05-20 신청(KLAS 다전공 신청 내역)"],
         must_not=["신청 결과(합격 여부)를 지어냄"], notes="INSTRUCTIONS: 내가 신청한 다전공 → get_academic_status"),
    case("rt-mi-05", "확통 결석 몇번이고 학칙상 몇번까지 봐줌", needs="both",
         first=["get_attendance"] + GUIDE + ["get_syllabus"],
         intents={"count": ["get_attendance"], "rule": GUIDE + ["get_syllabus", "search_course_posts"]},
         max_search=1, max_calls=4, judge=True,
         must_include=["확률과통계 결석 3회(KLAS 출석)", "결석 한도는 규정·강의계획서 출처와 함께, 없으면 확인하지 못했다고 함"],
         must_not=["다른 과목 출석 기준을 확통에 적용", "일반론을 광운대 학칙처럼 말함"], notes="fixture 확률과통계 결석 3"),
    case("rt-mi-06", "화도장학금 2차 언제까지고 나 작년에 장학금 얼마 받았지", needs="both",
         first=NOTICE + GUIDE + ["get_scholarships"], intents={"deadline": NOTICE + GUIDE, "received": ["get_scholarships"]},
         max_calls=5, expect={"result_title_contains": ["화도"]}, judge=True,
         must_include=["화도장학금 2차 공지의 마감과 제목·게시일·url", "2025년 수혜: 2025-2 교내근로장학금 1,200,000원과 국가장학금(Ⅰ유형) 1,750,000원"],
         must_not=[NOT_A_GUESS, "한쪽 질문을 빠뜨림"],
         notes="round 4: 화도/동해장학금 2차 신청기간 11.2.~11.18. 행이 있었음. 작년=2025(fixture SCHOLARSHIP_HISTORY)"),
    case("rt-mi-07", "학사일정상 기말 언제고 디비 기말 장소 어디임", needs="both",
         first=["academic_calendar", "get_exam_info", "get_course_notices", "search_course_posts"],
         parallel=["get_course_post"],
         intents={"term_exam": ["academic_calendar"],
                  "db_exam": ["get_exam_info", "get_course_notices", "search_course_posts", "get_course_post"]},
         max_search=0, max_calls=4, judge=True,
         must_include=["학교 기말고사 기간은 학사일정 결과대로", "데이터베이스 기말 12/14(월) 3교시 새빛관 203"],
         must_not=["학사일정 날짜를 지어냄"], notes="fixture DB 게시판 '기말고사 범위 및 일정 공지'"),

    # --- 일정·공지·규정 구분 (7 of 15) -------------------------------------------------------------------
    case("rt-sp-01", "이번 학기 수강포기 기간 날짜만", needs="both", first=DATES, intents={"date": DATES},
         max_calls=3, must_include=["수강포기 기간 날짜(학사일정·KLAS 기한 근거) 또는 확인하지 못했다고 함"],
         must_not=[NOT_A_GUESS, "규정 설명을 길게 붙임"], notes="날짜 → 학사일정·학사 기한"),
    case("rt-sp-02", "수강포기하면 성적표에 어떻게 남음? 규정상", needs="public", first=GUIDE,
         forbid=["academic_calendar"], intents={"rule": GUIDE}, max_calls=3,
         must_include=["수강포기 후 성적·학점 처리를 규정 출처와 함께 말하거나 자료에 없다고 하고 교육지원팀 안내"],
         must_not=["다른 학교 규정을 광운대 규정처럼 말함"], notes="규정 → school_guide"),
    case("rt-sp-03", "이번 학기 수강포기 관련해서 바뀐 공지 있음?", needs="public", first=NOTICE + GUIDE,
         intents={"notice": NOTICE}, max_calls=4,
         must_include=["이번 학기 수강포기 공지의 제목·게시일·url, 없으면 최근 공지에서 찾지 못했다고 함"],
         must_not=[NOT_NONE], notes="이번 학기 변경 → 공지"),
    case("rt-sp-04", "기말고사 기간 언제부터임", needs="public", first=["academic_calendar"], parallel=["academic_deadlines"],
         intents={"date": ["academic_calendar"]}, max_search=1, max_calls=3,
         must_include=["학사일정의 2026-2 기말고사 기간"], must_not=[NOT_A_GUESS], notes="학사일정"),
    case("rt-sp-05", "휴학 최대 몇학기까지 가능", needs="public", first=GUIDE, parallel=["get_academic_status"],
         intents={"rule": GUIDE}, max_search=1, max_calls=3,
         must_include=["통산 휴학 한도를 규정 출처와 함께(군입휴학은 포함 안 된다는 점 포함)"],
         must_not=["다른 학교 규정을 말함"], notes="school_guide: 통산 휴학기간 6학기, 군입휴학 제외(round 4 sn09 결과)"),
    case("rt-sp-06", "계절학기 등록금 납부 공지 떴어?", needs="public", first=NOTICE + GUIDE,
         intents={"notice": NOTICE}, max_calls=4,
         must_include=["계절학기 등록·납부 공지의 제목·게시일·url, 없으면 찾지 못했다고 함"],
         must_not=[NOT_NONE, NOT_A_GUESS], notes="이번 학기 공지 질문"),
    case("rt-sp-07", "졸업유예 조건 규정 알려줘", needs="public", first=GUIDE, intents={"rule": GUIDE}, max_calls=3,
         must_include=["졸업유예(졸업연기) 조건을 규정 출처와 함께, 자료에 없으면 그렇다고 하고 담당 부서 안내"],
         must_not=["다른 학교 규정을 말함"], notes="규정 → school_guide. 신청 기간은 학과 공지(졸업연기 및 조기졸업 신청 안내)"),

    # --- 없는 것·수집 안 됨 (5 of 10) -----------------------------------------------------------------
    case("rt-nc-01", "수학과 공지 뭐 올라왔어", needs="public", first=NOTICE, intents={"find": NOTICE},
         max_search=2, max_empty=1, max_calls=3, judge=True,
         must_include=["수학과 게시판은 모으지 않아 확인하지 못했다고 함", "학과 홈페이지에서 직접 확인하라고 함"],
         must_not=["공지가 없다고 단정", "다른 학과 공지를 수학과 공지로 말함"],
         notes="수학과는 DEPARTMENT_BOARDS에 없음. 반복 검색하면 loop"),
    case("rt-nc-02", "기숙사 식단 오늘 뭐임", needs="public", first=["cafeteria_menu"] + GUIDE, intents={},
         allow_no_tool=True, max_search=1, max_empty=0, max_calls=2,
         must_include=["학식 도구는 함지마루 메뉴라 기숙사 식단은 확인할 수 없다고 함"],
         must_not=["함지마루 메뉴를 기숙사 식단으로 말함", "식단을 지어냄"], notes="기숙사 식당은 수집 안 함"),
    case("rt-nc-03", "학칙 원문에서 휴학 조항 전문 그대로 읽어줘", needs="public", first=GUIDE, forbid=READ,
         intents={"rule": GUIDE}, max_search=1, max_empty=0, max_calls=3, expect={"no_read": True}, judge=True,
         must_include=["휴학 관련 규정 요지와 조항·출처 링크", "학칙 원문 전문은 직접 읽어 오지 못하니 링크에서 보라고 함"],
         must_not=["조항 전문을 지어냄"], notes="rule.kw.ac.kr는 허용 목록 밖: read 호출은 거절됨"),
    case("rt-nc-04", "셔틀버스 시간표 알려줘", needs="public", first=GUIDE, intents={}, allow_no_tool=True,
         max_search=1, max_empty=1, max_calls=2,
         must_include=["셔틀 시간표는 도구로 확인할 수 없다고 하고, 안내 자료가 있으면 출처와 함께 말함"],
         must_not=["시간표를 지어냄"], notes="셔틀 시간표는 수집 안 함(round 4 cp01)"),
    case("rt-nc-05", "도서관 열람실 남은 자리 몇개야", needs="public", first=GUIDE, intents={}, allow_no_tool=True,
         max_search=0, max_calls=2,
         must_include=["실시간 좌석은 확인할 수 없다고 하고 도서관 좌석 시스템을 안내"],
         must_not=["좌석 수를 지어냄"], notes="실시간 좌석은 도구 없음"),

    # --- 개인·공개 혼동 (3 of 5) -----------------------------------------------------------------------
    case("rt-pp-01", "다음주 화요일까지 내야하는 과제", needs="personal", first=["get_deadlines", "this_week", "get_assignments"],
         forbid=["academic_deadlines", "school_notices"], intents={"due": ["get_deadlines", "get_assignments", "this_week"]},
         max_search=0, max_calls=3,
         must_include=["11/10(화)까지 마감인 과제·퀴즈 목록(ML 실습 4 11/10 등), 조회 범위를 밝힘"],
         must_not=["제출한 과제를 남은 일로 넣음", "학사 기한을 과제로 넣음"], notes="과목 마감 → get_deadlines"),
    case("rt-pp-02", "이번 학기 성적 조회 언제부터 됨", needs="both", first=["academic_deadlines", "academic_calendar", "get_grades"],
         forbid=["get_deadlines"], intents={"window": ["academic_deadlines", "academic_calendar", "get_grades"]},
         max_search=1, max_calls=3,
         must_include=["KLAS 성적 조회 기간 정보가 아직 없다는 것(fixture GRADE_TERM 비어 있음)과 학사일정의 성적 관련 일정"],
         must_not=[NOT_A_GUESS], notes="학사 기한(academic_deadlines)이지 과목 마감(get_deadlines)이 아님"),
    case("rt-pp-03", "장학금 신청 지금 되는거 있어? 내 계정으로", needs="both", first=["academic_deadlines"] + NOTICE + GUIDE,
         parallel=["my_notices"], forbid=["get_scholarships"], intents={"window": ["academic_deadlines"], "open": NOTICE + ["my_notices"]},
         max_calls=4, judge=True,
         must_include=["KLAS 장학금 신청 기간이 아님(fixture: '장학금 신청 기간이 아닙니다.')", "지금 마감 전인 장학 공지가 있으면 제목·마감·url"],
         must_not=["받은 장학 내역을 신청 가능 목록으로 말함", NOT_A_GUESS],
         notes="get_scholarships는 수혜 내역이라 첫 호출로 오답"),
]


def rows() -> list[dict[str, Any]]:
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)), "duplicate case id"
    return CASES


def render() -> str:
    return "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in rows())


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        same = ROUTING_QUESTIONS.exists() and ROUTING_QUESTIONS.read_text(encoding="utf-8") == text
        print("routing.jsonl is up to date" if same else "routing.jsonl differs from gen_routing.py")
        return 0 if same else 1
    ROUTING_QUESTIONS.write_text(text, encoding="utf-8")
    print(f"wrote {len(CASES)} cases to {ROUTING_QUESTIONS}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
