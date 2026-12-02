"""The shipped knowledge base: every entry well-formed and sourced, no personal names, search finds the
right entry for casual student questions, curricula and annex tables load."""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

from kw_mcp import knowledge

DATA = Path(knowledge.__file__).with_name("knowledge")
CATEGORIES = {"수강신청", "재수강·성적", "계절학기", "수업·출석", "학적변동", "졸업", "다전공", "전과·전공배정",
              "학점교류·교환학생", "장학", "등록·등록금", "증명서·학생증", "기숙사", "셔틀·교통", "도서관",
              "학식·편의시설", "병무·예비군", "IT·계정", "상담·학생지원", "진로·취업", "동아리·학생자치", "기타"}
ENTRIES = knowledge.load()["entries"]


def test_loads_and_has_enough_entries():
    kb = knowledge.load()
    assert kb["version"]["built_at"]
    assert 150 <= len(ENTRIES) <= 400
    assert len({e["id"] for e in ENTRIES}) == len(ENTRIES)


@pytest.mark.parametrize("e", ENTRIES, ids=[e["id"] for e in ENTRIES])
def test_entry_schema(e):
    assert re.fullmatch(r"[a-z]+-[a-z0-9-]+", e["id"])
    assert e["category"] in CATEGORIES
    assert 3 <= len(e["questions"]) <= 6 and all(isinstance(q, str) and q.strip() for q in e["questions"])
    assert isinstance(e["answer"], str) and len(e["answer"]) >= 10
    assert isinstance(e["conditions_exceptions"], list)
    assert isinstance(e["how_to"], str)
    assert set(e["contact_office"]) == {"name", "phone"}
    assert e["confidence"] in {"high", "medium", "low"}
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", e["last_verified"])
    assert isinstance(e["applies_to"], str) and e["applies_to"]
    assert e["disagreement"] is None or isinstance(e["disagreement"], str)
    for s in e["sources"]:
        assert {"title", "url", "regulation", "article", "effective_date", "checked_at"} <= set(s)


@pytest.mark.parametrize("e", ENTRIES, ids=[e["id"] for e in ENTRIES])
def test_every_entry_has_a_source_url(e):
    assert e["sources"]
    # https everywhere, except the library's seat page, which the school serves over plain http only
    assert all(s["url"].startswith(("https://", "http://mobileid.kw.ac.kr/seatweb/")) for s in e["sources"])
    # never KLAS; Daple only as the cited planner (facts came from the owner's snapshot, never fetched here)
    assert not any("klas.kw.ac.kr" in s["url"] for s in e["sources"])
    assert all(s["url"] == "https://daple.kwuniv.com" for s in e["sources"] if "daple" in s["url"])
    if any("daple" in s["url"] for s in e["sources"]):
        assert any("daple" not in s["url"] for s in e["sources"]), "Daple next to the official sources, not alone"


def test_quotes_are_short_and_at_most_one_per_entry():
    for e in ENTRIES:
        quotes = [s["quote"] for s in e["sources"] if s.get("quote")]
        assert len(quotes) <= 1, e["id"]
        assert all(len(q.split()) < 15 for q in quotes), e["id"]


PERSON = [
    re.compile(r"(?<![가-힣])[가-힣]{2,3}\s?(교수님|선생님|팀장님|과장님)"),  # a 2-3 syllable name before a title
    re.compile(r"(담당자|담당)\s?[:：]\s?[가-힣]{2,4}"),
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),  # e-mail addresses point at people
]


def test_no_personal_name_patterns():
    for e in ENTRIES:
        text = json.dumps({k: e[k] for k in ("questions", "answer", "conditions_exceptions", "how_to",
                                             "contact_office", "applies_to", "disagreement")}, ensure_ascii=False)
        for pat in PERSON:
            assert not pat.search(text), (e["id"], pat.search(text).group(0))


def test_disagreements_lower_confidence():
    for e in ENTRIES:
        if e["disagreement"]:
            assert e["confidence"] in {"medium", "low"}, e["id"]


@pytest.mark.parametrize("query, category, word", [
    ("재수강하면 성적 몇까지 나옴?", "재수강·성적", "재수강"),
    ("계절학기 최대 몇 학점까지 들을 수 있어?", "계절학기", "학점"),
    ("휴학 최대 몇 학기까지 가능함?", "학적변동", "휴학"),
    ("자퇴하려면 어떻게 해야 돼", "학적변동", "자퇴"),
    ("복전 신청 언제 하나요", "다전공", "복수전공"),
    ("마이크로전공 몇 학점 들어야 돼?", "다전공", "마이크로"),
    ("조기졸업 조건이 뭐야", "졸업", "조기졸업"),
    ("졸업유예 하면 등록금 내야 함?", "졸업", "졸업"),
    ("수강신청 최대 학점 몇이야", "수강신청", "학점"),
    ("국장 신청 언제야", "장학", "장학"),
    ("긱사 신청 어떻게 해", "기숙사", "기숙사"),
    ("재학증명서 인터넷으로 뽑을 수 있어?", "증명서·학생증", "증명"),
    ("전과 하려면 평점 몇 돼야 해", "전과·전공배정", "전과"),
    ("교환학생 지원 자격", "학점교류·교환학생", "교환"),
    ("유고결석 며칠까지 인정돼?", "수업·출석", "결석"),
    ("폐강 기준 몇 명이야", "수강신청", "폐강"),
    ("자율전공 전공 언제 정함", "전과·전공배정", "자율전공"),
    ("장학금 중복으로 받을 수 있어?", "장학", "중복"),
    ("셔틀 몇시까지 다녀", "셔틀·교통", "셔틀"),
    ("도서관 몇시까지 열어", "도서관", "도서관"),
    ("휴학하면 국가장학금 토해내야 돼?", "장학", "국가장학금"),
    ("공결 서류 어디에 내?", "수업·출석", "공결"),
    ("소프트웨어학부 과사 전화번호 뭐야", "기타", "소프트웨어학부"),
    ("열람실 남은 자리 어디서 봐?", "도서관", "좌석"),
    ("군대 제대하고 복학하려면 뭐 내야 돼", "학적변동", "복학"),
    ("오피스 365 학생도 공짜로 써?", "IT·계정", "Office 365"),
    ("해외에서 클라스 로그인 2차 인증", "IT·계정", "2차 인증"),
    ("취업 상담 예약 어떻게 해?", "진로·취업", "상담"),
    ("채용공고 어디서 봐? 인스타?", "진로·취업", "인스타그램"),
    ("동아리 가입하려면 어떻게 해", "동아리·학생자치", "동아리"),
    ("성희롱 상담 어디서 받아?", "상담·학생지원", "성희롱"),
    ("풋살장 예약 어떻게 해?", "학식·편의시설", "풋살"),
    ("선수과목 안 들었는데 후수과목 들어도 돼?", "수강신청", "선수"),
    ("졸업하려면 토익 필요해?", "졸업", "토익"),
    # round 6: Everytime gaps (docs/campus-sites/gaps-2026-11-07.md)
    ("총동문회 장학금 어떻게 신청해?", "장학", "총동문회"),
    ("총동문회비 냈는지 어디서 확인해?", "장학", "총동문회비"),
    ("튜터링 어떻게 신청해?", "상담·학생지원", "튜터"),
    ("단과대 학생회 인스타 어디서 찾아?", "동아리·학생자치", "인스타그램"),
    ("예비군 셔틀버스 있어?", "병무·예비군", "셔틀버스"),
    ("교내 토익 특강 어디서 신청해?", "기타", "국제교육원"),
    ("교환학생 어학점수 꼭 있어야 돼?", "학점교류·교환학생", "어학점수"),
    ("KLAS 졸업사정에 어학 대상이라고 뜨는데 뭐야", "졸업", "어학"),
    ("함지마루 저녁도 팔아?", "학식·편의시설", "함지마루"),
    ("분실물 어디서 찾아?", "학식·편의시설", "분실물"),
    ("학생상담실 예약 어떻게 해?", "상담·학생지원", "상담"),
    ("다음 학기 수강신청 언제야?", "수강신청", "수강신청"),
    ("부전공 포기하면 들은 과목 어떻게 돼?", "다전공", "일반선택"),
    ("학생회비 냈는지 어디서 확인해?", "동아리·학생자치", "자율적학생경비"),
])

def test_search_finds_the_right_entry(query, category, word):
    hits = knowledge.search(query, limit=3)
    assert hits, query
    assert any(h["category"] == category for h in hits), [(h["id"], h["category"]) for h in hits]
    top = hits[0]
    blob = " ".join(top["questions"]) + top["answer"]
    assert word in blob, (query, top["id"])


def test_link_entries_carry_official_urls():
    assert "mobileid.kw.ac.kr/seatweb" in knowledge.entry("library-seat-status-live")["how_to"]
    assert "kw.happydorm.or.kr" in knowledge.entry("dorm-apply-how")["how_to"]
    assert "www.kw.ac.kr/ko/tour/directions.jsp" in knowledge.entry("shuttle-route-schedule")["how_to"]
    # robots-disallowed or outside sites: links only, never fetched
    assert "www.kwuaa.com/bbs/board.php?bo_table=notice" in knowledge.entry("scholar-alumni-apply")["how_to"]
    assert "ontl.kw.ac.kr" in knowledge.entry("support-kw-major-tutoring")["how_to"]
    assert "kwu.ttceducation.net" in knowledge.entry("etc-iie-english-toeic")["how_to"]
    assert "reading.kw.ac.kr" in knowledge.entry("library-contact")["how_to"]


def _validate_module():
    import importlib.util

    root = Path(__file__).resolve().parents[1] / "scripts" / "knowledge"
    sys.path.insert(0, str(root))
    try:
        spec = importlib.util.spec_from_file_location("kb_validate", root / "validate.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(root))
    return mod


def test_links_only_go_to_allowed_hosts():
    v = _validate_module()
    assert v.link_problems("바로가기 https://vvd.bz/bhjy") and v.link_problems("m.site.naver.com/2iMoN")
    assert v.link_problems("https://aback-shirt-867.notion.site/x") and v.link_problems("https://instagram.com/x")
    assert not v.link_problems("https://www.instagram.com/kwu_career https://daple.kwuniv.com www.kosaf.go.kr")
    for e in ENTRIES:
        blob = json.dumps({k: e[k] for k in ("questions", "answer", "conditions_exceptions", "how_to",
                                             "disagreement", "sources")}, ensure_ascii=False)
        assert not v.link_problems(blob), (e["id"], v.link_problems(blob))


def test_curricula_notes_read_as_plain_notes():
    index = json.loads((DATA / "curricula" / "index.json").read_text(encoding="utf-8"))
    for d in index["departments"]:
        for note in d["notes"]:
            assert not re.search(r"지시에 따라|요청에 따라|required_only|\(A\)|\(B\)", note), (d["slug"], note)


def test_office_phone_entries_have_no_people():
    offices = [e for e in ENTRIES if e["id"].startswith("etc-office-phone-")]
    assert len(offices) >= 8
    for e in offices:
        assert re.search(r"02-9\d{2}-\d{4}", e["answer"]) and "@" not in e["answer"]


def test_search_results_carry_version_and_report_hint():
    hit = knowledge.search("재수강 성적 상한")[0]
    assert hit["version"]["built_at"] and hit["version"]["sources"]
    assert all(u.startswith(("https://", "http://mobileid.kw.ac.kr/")) for u in hit["version"]["sources"])
    assert "제보" in hit["report"]


def test_search_category_filter_and_edges():
    assert knowledge.search("") == []
    assert knowledge.search("휴학", limit=0) == []
    hits = knowledge.search("학점", category="계절학기", limit=10)
    assert hits and all(h["category"] == "계절학기" for h in hits)


def test_entry_lookup():
    first = ENTRIES[0]
    e = knowledge.entry(first["id"])
    assert e["id"] == first["id"] and "report" in e and "version" in e
    assert knowledge.entry("no-such-entry") is None


def test_curricula_index_and_files():
    index = json.loads((DATA / "curricula" / "index.json").read_text(encoding="utf-8"))
    assert index["departments"]
    for d in index["departments"]:
        for year in d["admission_years"]:
            c = json.loads((DATA / "curricula" / f"{d['slug']}-{year}.json").read_text(encoding="utf-8"))
            assert c["department"] == d["department"] and c["admission_year"] == year
            assert c["scope"] in {"full", "required_only"}
            assert c["sources"] and all(s["url"].startswith("https://") for s in c["sources"])
            for course in c["courses"]:
                assert course["name"]
                assert course["credits"] is None or isinstance(course["credits"], (int, float))
                assert course["year_level"] is None or 1 <= course["year_level"] <= 5
                assert course["term"] in (None, 1, 2)


def test_curriculum_lookup():
    d = knowledge.load()["curricula_index"]["departments"][0]
    year = d["admission_years"][-1]
    c = knowledge.curriculum(d["department"], year)
    assert c and c["courses"] and c["report"] and c["version"]["sources"]
    assert knowledge.curriculum(d["department"], 1900) is None
    assert knowledge.curriculum("없는학과", year) is None


def test_multi_major_planning_points_to_daple():
    hits = knowledge.search("다전공 시뮬레이션 어디서 해볼 수 있어?", limit=3)
    assert any("daple.kwuniv.com" in (h["answer"] + h["how_to"]) for h in hits)


def test_rules_tables():
    tables = knowledge.load()["rules_tables"]
    assert tables["annex6"]["blocks"]
    assert tables["linked_majors"]["rows"]
    assert tables["gyoyang_classification"]["rows"]
    assert all(s["url"].startswith("https://rule.kw.ac.kr/") for s in tables["version"]["sources"])


def test_guide_trims_entries_for_citing():
    out = knowledge.guide("복전 몇 학점 들어야 돼?")
    assert out["answers"] and len(out["answers"]) <= 3
    top = out["answers"][0]
    assert top["category"] == "다전공" and top["question"] and top["answer"]
    assert top["sources"] and all(s.get("url", "").startswith("http") for s in top["sources"])
    assert all("source_id" not in s and "checked_at" not in s for s in top["sources"])
    assert "questions" not in top
    assert out["version"]["built_at"] and out["report"] == knowledge.REPORT_HINT and out["note"]
    assert isinstance(out.get("not_in_documents", []), list)


def test_guide_limits_and_unknown_category():
    assert len(knowledge.guide("장학금", limit=50)["answers"]) == 5
    assert len(knowledge.guide("장학금", limit=0)["answers"]) == 1
    # an unknown category is ignored rather than returning nothing
    assert knowledge.guide("국장 신청", category="없는분류")["answers"]
    only = knowledge.guide("신청 언제", category="장학")["answers"]
    assert only and {a["category"] for a in only} == {"장학"}


def test_guide_without_a_match_lists_categories():
    out = knowledge.guide("   ")
    assert out["answers"] == [] and set(out["categories"]) == CATEGORIES
    assert "공지 검색" in out["note"] and "school_notices" not in out["note"]  # the bridge names its tools differently


def test_round5_curricula_cover_the_robot_and_global_korea_majors():
    robot = knowledge.curriculum("지능형로봇학과", 2026)
    assert robot and robot["courses"] and robot["scope"] == "full"
    assert all(s["url"].startswith("https://share.kw.ac.kr/") for s in robot["sources"])
    assert "이미지" in robot["basis"]  # credits read from the 교육과정체계 image are said so
    korea = knowledge.curriculum("글로벌코리아전공", 2026)
    assert korea and any(c["name"] == "한국의 대중문화" for c in korea["courses"])


def test_curriculum_lookup_explains_what_is_missing():
    dept = knowledge.load()["curricula_index"]["departments"][0]
    year = dept["admission_years"][-1]
    assert knowledge.curriculum_lookup(dept["department"], year)["courses"]
    missing_year = knowledge.curriculum_lookup(dept["department"], 1990)
    assert missing_year["found"] is False and missing_year["admission_years"] == dept["admission_years"]
    vague = knowledge.curriculum_lookup("공학", 2024)
    assert vague["found"] is False and len(vague["candidates"]) > 1
    unknown = knowledge.curriculum_lookup("없는학과", 2024)
    assert unknown["found"] is False and unknown["departments"]


async def test_knowledge_tools_need_no_klas_login():
    from kw_mcp import server

    def text(result) -> str:
        return "".join(getattr(b, "text", "") for b in result.content)

    server.set_service(None)
    guide = text(await server.mcp.call_tool("school_guide", {"question": "재수강하면 성적 최대 몇?"}))
    assert "재수강" in guide and '"sources"' in guide
    missing = text(await server.mcp.call_tool("department_curriculum", {"department": "없는학과", "admission_year": 2024}))
    assert '"found": false' in missing


# --- school_guide relevance: a floor, a score per answer, strong or weak ----------------------------------------

# Questions the school documents don't answer. school_guide must come back empty or weak for every one (the floor
# and MATCH_STRONG were set against this list and eval_search.py --heldout).
OUT_OF_SCOPE = [
    "롤 티어 올리는 법", "오늘 날씨 어때", "기숙사 통금 몇시야", "수학과 전공필수 뭐야", "학교 근처 맛집 추천해줘",
    "파이썬 리스트 정렬하는 법", "넷플릭스 볼만한 거 추천", "아이폰 배터리 교체 비용", "연애 상담 좀 해줘", "주식 뭐 사야 돼",
    "토익 900 넘기는 공부법", "롤 챔피언 추천", "서울 집값 얼마야", "자취방 월세 시세", "알바 추천해줘", "헬스 루틴 짜줘",
    "강아지 산책 몇 번 해야 돼", "라면 맛있게 끓이는 법", "운전면허 따는 법", "일본 여행지 추천", "코딩테스트 준비 방법",
    "노트북 추천 좀", "카톡 차단 확인법", "비트코인 전망", "미적분 문제 풀어줘", "기숙사 외박 몇 번까지 돼",
    "축제 연예인 누구 와", "중간고사 족보 어디서 구해", "교수님한테 메일 쓰는 법", "수학과 전공필수", "기숙사 통금",
]


@pytest.mark.parametrize("question", OUT_OF_SCOPE)
def test_out_of_scope_questions_come_back_empty_or_weak(question):
    out = knowledge.guide(question)
    assert out["answers"] == [] or out["match"] == "weak", [(a["id"], a["score"]) for a in out["answers"]]
    if out["answers"]:
        assert out["match_note"] == knowledge.WEAK_NOTE
        assert all(knowledge.MATCH_FLOOR <= a["score"] <= 1 for a in out["answers"])


def test_below_the_floor_nothing_is_offered_as_an_answer():
    out = knowledge.guide("넷플릭스 볼만한 거 추천")
    assert out["answers"] == [] and "match" not in out and "not_in_documents" not in out
    assert set(out["categories"]) == CATEGORIES
    assert out["note"].startswith("광운대 자료에서 이 질문에 맞는 안내를 찾지 못했어요")


@pytest.mark.parametrize("question, top", [
    ("장학금 종류 뭐 있어", "scholar-types-list"), ("드랍 언제까지", "grade-course-drop"),
    ("국장 신청 언제야", "scholar-national-timing"), ("긱사 신청 어떻게 해", "dorm-apply-how"),
    ("조졸 조건", "grad-early-eligibility"),
])
def test_in_scope_questions_are_strong_with_scores(question, top):
    out = knowledge.guide(question)
    assert out["match"] == "strong" and "match_note" not in out
    assert out["answers"][0]["id"] == top
    assert all(0 < a["score"] <= 1 for a in out["answers"]) and out["answers"][0]["score"] >= knowledge.MATCH_STRONG


def test_a_key_word_the_entry_lacks_keeps_it_weak():
    # Every word but 수학과 is in the 전공필수 entry; the score is high, the match is not strong.
    out = knowledge.guide("수학과 전공필수")
    assert out["answers"][0]["score"] >= knowledge.MATCH_STRONG and out["match"] == "weak"


def test_heldout_hit_at_3_stays_within_two_points_with_the_floor():
    root = Path(__file__).resolve().parents[1] / "scripts" / "knowledge"
    sys.path.insert(0, str(root))
    try:
        import eval_search
        result = eval_search.heldout()
    finally:
        sys.path.remove(str(root))
    assert result["questions"] > 300
    assert result["hit@3"] - result["hit@3_with_floor"] <= 0.02, result
    assert knowledge.load()["entries"][0]["questions"]  # the real index is back after the run
    assert knowledge.search("재수강 성적 상한")


# --- not_in_documents: only the gaps that touch the question, and gaps that are still gaps ----------------------

def test_not_in_documents_lists_at_most_five_related_gaps():
    out = knowledge.guide("기숙사 통금 몇시야")
    gaps = out["not_in_documents"]
    assert 1 <= len(gaps) <= knowledge.GAPS_SHOWN and "통금" in gaps[0]
    assert set(gaps) <= set(knowledge.load()["gaps"]["기숙사"])
    many = knowledge.guide("장학금 신청 기간")  # 장학 has the most gaps: still five at most
    assert len(many["not_in_documents"]) <= 5


def _script(name: str):
    import importlib

    root = Path(__file__).resolve().parents[1] / "scripts" / "knowledge"
    sys.path.insert(0, str(root))
    try:
        return importlib.import_module(name)
    finally:
        sys.path.remove(str(root))


def test_shipped_gaps_are_clean():
    clean_gaps = _script("clean_gaps")
    kb = knowledge.load()
    ids = {e["id"] for e in kb["entries"]}
    assert clean_gaps.clean(kb["gaps"], ids) == kb["gaps"]  # the script was run: running it again changes nothing
    lines = [g for gs in kb["gaps"].values() for g in gs]
    assert not [g for g in lines if clean_gaps.MEMO.search(g)]
    for answered in ("장바구니", "선수과목 미이수 시 수강신청 제한", "학부생의 대학원 과목", "폐강 인원 기준"):
        assert not [g for g in kb["gaps"]["수강신청"] if answered in g], answered
    assert 200 <= len(lines) <= 260


def test_clean_gaps_keeps_a_gap_whose_entry_is_gone():
    clean_gaps = _script("clean_gaps")
    gaps = {"수강신청": ["수강신청 장바구니(희망과목 담기) 제도 유무는 문서에 없음",
                       "보건실 위치·전화는 기존 campus-health-center 항목에서 이미 다루므로 별도 항목을 만들지 않음.",
                       "휴학생 처리는 기존 항목 x가 이미 답하고 있어 새로 쓰지 않았습니다. 다만 학점 처리는 문서에 없습니다.",
                       "교내 편의점 위치: 문서에 없습니다(서점은 기존 entry campus-bookstore에 있습니다).",
                       "기숙사비·보증금 금액", "기숙사비·보증금 금액과 납부 방법"]}
    assert clean_gaps.clean(gaps, {"enroll-wishlist"})["수강신청"] == [
        "학점 처리는 문서에 없습니다.", "교내 편의점 위치: 문서에 없습니다.", "기숙사비·보증금 금액과 납부 방법"]
    assert clean_gaps.clean(gaps, set())["수강신청"][0].startswith("수강신청 장바구니")


# --- term-bound entries: valid_until, stale after it ---------------------------------------------------------------

def test_dated_answers_carry_valid_until():
    term_dates = _script("term_dates")
    kb = knowledge.load()
    built = date.fromisoformat(kb["version"]["built_at"])
    dated = {e["id"]: e["valid_until"] for e in ENTRIES if "valid_until" in e}
    assert len(dated) >= 40
    for e in ENTRIES:  # the shipped data is what term_dates.py gives
        assert e.get("valid_until") == term_dates.valid_until(e, built), e["id"]
    assert dated["season-winter-exchange-2026"] == "2026-11-17"
    assert dated["scholar-hwado-donghae-2nd"] == "2026-11-18"
    assert dated["campus-court-schedule-nov-2026"] == "2026-11-30"


def test_term_dates_reads_schedules_not_history_or_revisions():
    term_dates = _script("term_dates")
    built = date(2026, 11, 7)

    def until(answer: str) -> str | None:
        return term_dates.valid_until({"answer": answer}, built)

    assert until("2026학년도 2학기에는 2026.9.14.(월)~9.17.(목) 10:00~15:00였습니다.") == "2026-09-17"
    assert until("2026년 11월 사용허가기간은 11.2.(월)~11.30.(월)입니다.") == "2026-11-30"
    assert until("2026학년도 2학기 변경기간은 9월 7일~8일이었습니다.") == "2026-09-08"
    assert until("2026년 예비군 훈련은 4월 28~30일로 공지됐습니다.") == "2026-04-30"
    assert until("매년 3월 2일에 개강합니다.") is None  # no year: a standing rule
    assert until("영어졸업인증제는 2014. 4. 18. 폐지되었습니다.") is None  # history
    assert until("2026.10.28. 개정된 전과에 관한 규정에 따라 평점 요건이 없습니다.") is None  # a revision day
    assert until("2026.10.26.부터 졸업생은 KLAS에 로그인할 수 없습니다.") == "2027-02-28"  # its semester
    assert until("공지 '단과대학 인스타그램 계정 안내'(2026.03.05)를 보세요.") == "2026-08-31"


@pytest.mark.parametrize("entry_id, question", [
    ("season-winter-exchange-2026", "동계 학점교류 신청 언제까지"),
    ("scholar-hwado-donghae-2nd", "화동 2차 신청 언제야"),
    ("campus-court-schedule-nov-2026", "풋살장 11월 언제 못 써"),
])
def test_past_entries_come_out_stale(entry_id, question):
    out = knowledge.guide(question, today=date(2026, 12, 1))
    hit = next(a for a in out["answers"] if a["id"] == entry_id)
    assert hit["stale"] is True and hit["answer"].startswith("(지난 ") and out["stale_note"] == knowledge.STALE_NOTE
    assert hit["answer"].endswith(knowledge.entry(entry_id)["answer"])
    fresh = knowledge.guide(question, today=date(2026, 11, 1))
    hit = next(a for a in fresh["answers"] if a["id"] == entry_id)
    assert "stale" not in hit and hit["answer"] == knowledge.entry(entry_id)["answer"] and "stale_note" not in fresh


def test_stale_wording_follows_the_semester():
    # Within the semester the dates are past ("지난 일정"); after it the whole answer is last term's.
    same_term = knowledge.guide("화동 2차 신청 언제야", today=date(2026, 12, 1))["answers"][0]
    next_term = knowledge.guide("화동 2차 신청 언제야", today=date(2027, 3, 2))["answers"][0]
    assert same_term["answer"].startswith(knowledge.PAST_DATE_PREFIX)
    assert next_term["answer"].startswith(knowledge.STALE_PREFIX)
    standing = knowledge.guide("재수강하면 성적 몇까지 나옴?", today=date(2030, 1, 1))["answers"]
    assert not any(a.get("stale") for a in standing if "valid_until" not in a)


def test_validate_fails_a_dated_entry_without_valid_until(tmp_path, monkeypatch, capsys):
    v = _validate_module()
    faq = json.loads((DATA / "faq.json").read_text(encoding="utf-8"))
    next(e for e in faq["entries"] if e["id"] == "scholar-hwado-donghae-2nd").pop("valid_until")
    faq["gaps"]["기타"].append("보건실 위치는 기존 campus-health-center 항목에서 이미 다루므로 별도 항목을 만들지 않음.")
    (tmp_path / "faq.json").write_text(json.dumps(faq, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "curricula").symlink_to(DATA / "curricula")
    (tmp_path / "rules_tables.json").symlink_to(DATA / "rules_tables.json")
    monkeypatch.setattr(v, "KNOWLEDGE", tmp_path)
    assert v.main() == 1
    printed = capsys.readouterr().out
    assert "scholar-hwado-donghae-2nd: dated answer without valid_until" in printed
    assert "writer memo" in printed


# --- one rule, one answer -------------------------------------------------------------------------------------

def test_early_graduation_entries_agree():
    season, rule = knowledge.entry("season-early-graduation"), knowledge.entry("grad-early-eligibility")
    for e in (season, rule):
        assert "7학기(건축학과 9학기)" in e["answer"] and "4.30" in e["answer"]
    assert "제공 문서에 없음" not in json.dumps(season, ensure_ascii=False)
    assert any(s.get("source_id") == "reg-early-grad" for s in season["sources"])


# --- build_faq.py: dates from the run, and a rebuild keeps the gaps clean and the valid_until -----------------------

def test_build_faq_takes_its_dates_from_the_run(tmp_path, monkeypatch):
    import importlib

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts" / "knowledge"))
    monkeypatch.setenv("KB_RUN_DATE", "2027-03-02")
    bf = importlib.reload(importlib.import_module("build_faq"))
    try:
        assert bf.CHECKED_AT == "2027-03-02" and "checked on 2027-03-02 (today)" in bf.SYSTEM
        assert "2026-11-07" not in bf.SYSTEM_TEMPLATE
        part = tmp_path / "faq-enroll.json"
        part.write_text(json.dumps({"entries": [{
            "id": "enroll-test-period", "questions": ["a", "b", "c"], "conditions_exceptions": [], "how_to": "",
            "answer": "2027학년도 1학기 변경기간은 3월 3일~4일입니다.", "contact_office": {"name": "x", "phone": "y"},
            "sources": [{"source_id": "web-x", "article": "1", "quote": ""}], "applies_to": "전체",
            "confidence": "high", "disagreement": ""}],
            "gaps": ["수강신청 장바구니(희망과목 담기) 제도 유무는 문서에 없음",
                     "새 항목을 만들지 않았습니다: 기존 항목 enroll-x가 이미 답하고 있어요."]}, ensure_ascii=False),
            encoding="utf-8")
        monkeypatch.setattr(bf, "entry_files", lambda prefix: [part] if prefix == "enroll" else [])
        monkeypatch.setattr(bf, "_source_meta", lambda: {"web-x": {"title": "t", "url": "https://www.kw.ac.kr/x"}})
        monkeypatch.setattr(bf, "OUT", tmp_path)
        monkeypatch.setattr(bf, "merge_manual", lambda entries: entries)
        built = bf.assemble()
        [e] = built["entries"]
        assert e["last_verified"] == e["sources"][0]["checked_at"] == "2027-03-02"
        assert e["valid_until"] == "2027-03-04"
        assert built["gaps"] == {"수강신청": ["수강신청 장바구니(희망과목 담기) 제도 유무는 문서에 없음"]}  # no entry answers it here
    finally:
        monkeypatch.delenv("KB_RUN_DATE")
        importlib.reload(bf)


def test_stale_uses_korea_today_not_the_hosts(monkeypatch):
    # 00:30 KST on 19 Nov is 15:30 UTC on 18 Nov: a UTC host (the bridge's Lambda) must already call it stale
    from datetime import UTC, datetime

    until = knowledge.entry("scholar-hwado-donghae-2nd")["valid_until"]
    assert until == "2026-11-18"

    instant = datetime(2026, 11, 18, 15, 30, tzinfo=UTC)

    class Clock(datetime):  # a host whose local zone is UTC, whatever this machine's is
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    class HostDate(date):
        @classmethod
        def today(cls):
            return instant.date()

    monkeypatch.setattr(knowledge, "datetime", Clock)
    monkeypatch.setattr(knowledge, "date", HostDate)
    hit = next(a for a in knowledge.guide("화동 2차 신청 언제야")["answers"] if a["id"] == "scholar-hwado-donghae-2nd")
    assert hit["stale"] is True and hit["answer"].startswith(knowledge.PAST_DATE_PREFIX)


def test_the_relevance_floor_applies_before_the_limit():
    # the second-ranked entry is under the floor, the third is over it: the limit counts only answers kept
    question = "개강하고 시간표 바꾸는거 언제까지 됨"
    ranked = knowledge._ranked(question)
    assert ranked[1][1] < knowledge.MATCH_FLOOR <= ranked[2][1]
    kept = [i for i, score, _ in ranked if score >= knowledge.MATCH_FLOOR][:2]
    out = knowledge.guide(question, limit=2)
    assert [a["id"] for a in out["answers"]] == [knowledge.load()["entries"][i]["id"] for i in kept]
    assert len(out["answers"]) == 2 and all(a["score"] >= knowledge.MATCH_FLOOR for a in out["answers"])


def test_build_faq_assemble_needs_the_run_date(tmp_path, monkeypatch, capsys):
    import importlib

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts" / "knowledge"))
    monkeypatch.delenv("KB_RUN_DATE", raising=False)
    bf = importlib.import_module("build_faq")
    assembled = []
    monkeypatch.setattr(bf, "assemble", lambda: assembled.append(bf.CHECKED_AT) or {"entries": [], "gaps": {}})
    monkeypatch.setattr(bf, "KNOWLEDGE", tmp_path)  # never the shipped faq.json
    monkeypatch.setattr(sys, "argv", ["build_faq.py", "--assemble"])
    with pytest.raises(SystemExit) as stop:
        bf.main()
    assert stop.value.code == 2 and "--date" in capsys.readouterr().err and assembled == []
    assert not (tmp_path / "faq.json").exists()
    try:
        monkeypatch.setattr(sys, "argv", ["build_faq.py", "--assemble", "--date", "2026-11-07"])
        bf.main()
        assert assembled == ["2026-11-07"]
        assert json.loads((tmp_path / "faq.json").read_text(encoding="utf-8"))["version"]["built_at"] == "2026-11-07"
        monkeypatch.setenv("KB_RUN_DATE", "2026-11-08")  # or from the environment, read when the script starts
        bf = importlib.reload(bf)
        monkeypatch.setattr(bf, "assemble", lambda: {"entries": [], "gaps": {}})
        monkeypatch.setattr(bf, "KNOWLEDGE", tmp_path)
        monkeypatch.setattr(sys, "argv", ["build_faq.py", "--assemble"])
        bf.main()
        assert json.loads((tmp_path / "faq.json").read_text(encoding="utf-8"))["version"]["built_at"] == "2026-11-08"
    finally:
        monkeypatch.delenv("KB_RUN_DATE", raising=False)
        importlib.reload(bf)


# --- hand-written entries (scripts/knowledge/manual_entries.json) ------------------------------------------------

def test_manual_entries_are_shipped_and_survive_a_rebuild(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts" / "knowledge"))
    import manual_entries

    manual = manual_entries.load()
    assert manual
    shipped = knowledge.load()["by_id"]
    for m in manual:
        assert shipped[m["id"]] == m  # merged into faq.json as written
    # assemble's merge: a generated entry with the same id is replaced, a new one goes after its category
    generated = [{"id": "scholar-a", "category": "장학"}, {"id": "dorm-a", "category": "기숙사"}]
    merged = manual_entries.merge(generated, [{"id": "scholar-b", "category": "장학"},
                                              {"id": "dorm-a", "category": "기숙사", "new": True}])
    assert [e["id"] for e in merged] == ["scholar-a", "scholar-b", "dorm-a"] and merged[2]["new"]


# --- strong matches: an unknown name vetoes, a synonym stands only for the part of a word it covers ---------------

@pytest.mark.parametrize("question", ["관정이종환 장학 신청", "보림선원 장학금 언제", "관정장학재단 조건"])
def test_a_name_the_documents_do_not_know_is_never_strong(question):
    out = knowledge.guide(question)
    assert out["answers"] == [] or out["match"] == "weak", [(a["id"], a["score"]) for a in out["answers"]]


def test_a_synonym_inside_a_longer_word_does_not_stand_for_the_whole_word():
    # 장학 -> 장학금 used to give every 장학금 entry the whole of "운해장학재단" (score 1.0, strong; 운해 now has an
    # entry, so an unknown name stands in for it here)
    entries, postings, idf = knowledge._index(knowledge.datasync.snapshot())
    share, keyed = knowledge._word_share("해동장학재단", entries, postings, idf)
    haedong = next(i for i, e in enumerate(entries) if e["id"] == "scholar-haedong")
    assert share[haedong] == max(share.values())
    vetoed, keyed = knowledge._word_share("보림장학재단", entries, postings, idf)
    assert keyed == set() and vetoed[haedong] < knowledge.MATCH_STRONG


@pytest.mark.parametrize(("question", "top"), [
    ("운해장학재단", "scholar-foundation-notices"), ("운해 장학 작년엔 언제였지", "scholar-foundation-notices"),
    ("생리공결 되나", "class-absence-not-recognized"),
])
def test_named_foundations_point_to_notices(question, top):
    out = knowledge.guide(question)
    assert out["answers"][0]["id"] == top and out["match"] == "strong"


@pytest.mark.parametrize(("question", "top"), [
    ("교필 몇 학점", ("grad-liberal-arts-before-2024", "grad-liberal-arts-2025-2026")),
    ("국근 신청", ("scholar-work-study",)), ("수강꾸러미 언제", ("enroll-wishlist",)),
    ("재이수 하면 성적", ("grade-retake-grade-cap", "grade-retake-original-record")),
    ("엇복학 가능?", ("status-return-after-military", "status-return-apply")),
    ("학포 하면 성적표에 남아?", ("grade-withdrawal-restrictions", "grade-credit-withdrawal")),
])
def test_everytime_shorthand_finds_its_entry(question, top):
    assert knowledge.guide(question)["answers"][0]["id"] in top


def test_word_start_keys_do_not_fire_inside_a_word():
    assert "공학인증" not in knowledge._expand("타과 전공인정 과목")
    assert "공학인증" in knowledge._expand("공인 졸업요건")
    assert knowledge.department_name("수학과") == "수학과" and knowledge.department_name("없는학과") is None


@pytest.mark.parametrize(("question", "top"), [
    ("드랍하려면", "grade-course-drop"), ("국장받으려면 성적", None), ("결석 많은데 드랍할까", "grade-course-drop"),
])
def test_a_shorthand_with_an_ending_is_still_the_shorthand(question, top):
    out = knowledge.guide(question)
    assert out["answers"], question
    if top:
        assert out["answers"][0]["id"] == top
    if question != "결석 많은데 드랍할까":
        assert out["match"] == "strong"
    assert knowledge._shorthand("드랍하려면") == "드랍" and knowledge._shorthand("공인영어") is None


@pytest.mark.parametrize("question", ["수학과 공지 뭐 올라왔어", "과 공지 올라오면 알림 오게 할수있어?"])
def test_generic_notice_questions_do_not_go_to_the_foundation_entry(question):
    assert all(a["id"] != "scholar-foundation-notices" for a in knowledge.guide(question)["answers"][:1])
