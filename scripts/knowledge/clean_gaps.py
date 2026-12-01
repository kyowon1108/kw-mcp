"""Tidies faq.json's gaps (what the documents don't say, per category) so not_in_documents stays true and short.

    python clean_gaps.py            # rewrite faq.json's gaps and print counts per category
    python clean_gaps.py --check    # print what would change, write nothing

Three passes, the same ones build_faq.py --assemble runs on a rebuild:
1. ANSWERED: a gap line an existing entry now answers is dropped, but only while that entry is in the data
   (a rebuild without it keeps the gap). Lines are matched by their start.
2. Pipeline memos ("기존 항목 …이 이미 답하고 있어", "새 항목을 만들지 않았습니다") are notes from the writer, not
   gaps: a memo in parentheses is cut out; a line that is only a memo is dropped, and one that goes on with
   "다만 …" keeps that part.
3. Near-duplicates in one category keep the longer line, in the first one's place: two lines are the same gap
   when DUPLICATE of the shorter one's character bigrams are in the other, once the stock wording ("문서에
   없습니다", "확인 필요", phone numbers, parentheses) is left out. REPEATS lists, by their start, the
   restatements that check misses (another line of the same category already says it); they are dropped.
"""

from __future__ import annotations

import argparse
import json
import os
import re

# entry id -> starts of the gap lines that entry answers (checked by hand against the entry's answer)
ANSWERED: dict[str, tuple[str, ...]] = {
    "enroll-wishlist": ("수강신청 장바구니(희망과목 담기)", "수강신청 장바구니(희망과목 사전담기)",
                        "장바구니(희망과목 사전담기) 제도는"),
    "enroll-prerequisite": ("선수과목 미이수 시 수강신청 제한 여부",),
    "enroll-grad-linked-courses": ("학부생의 대학원 과목 수강 가능 여부",),
    "enroll-course-closure-criteria": ("폐강 인원 기준(교과과정 편성", "정규학기 폐강기준의 구체적 인원 수",
                                       "정규학기(따라서 계절학기) 폐강 인원 기준"),
    "season-fee": ("계절수업운영에 관한 규정(계절학기 등록금·신청 절차)은 제공되지 않음",),
    "tuition-excess-semester": ("9학기 이상 등록 시 부분 등록금",),
    "class-absence-f": ("출석 미달 과목의 성적표 표기 방식",),
    "class-absence-claim-procedure": ("유고결석 인정 사유와 신청 절차가 문서에 없습니다",),
    "grade-f-credit": ("F 학점의 평점평균 반영 여부",),
    "season-retake": ("계절학기 수강으로 재수강할 수 있는지",),
    "enroll-extra-credits": ("조건부 최대학점 추가신청제도·학점이월제도의 요건",),
    "cert-fee": ("성적증명서 등 제증명 발급 수수료 금액", "제증명 발급 수수료와 온라인 발급 경로"),
    "grade-retake-grade-cap": ("계절학기 재수강 시 취득 성적 상한",),
    "class-excused-absence-days": ("유고결석 사유별 결석 허용기간(수업 운영 규정 별표4)",
                                  "[별표4]에서 배우자 사망의 결석 허용기간"),
    "class-job-interview-absence": ("취업면접으로 인한 결석의 공결 인정", "취업 면접이 '그 밖에 총장이 인정한 경우'"),
    "class-reserve-training": ("예비군·병역 공결의 구체적 신청 경로", "예비군 훈련 참석 시 수업 공결"),
    "career-internship-apply-contact": ("현장실습지원팀 연락처", "현장실습지원팀 전화번호·위치"),
    "enroll-closed-course-change": ("폐강 이후 처리(대체 과목 수강신청 기간",),
    "season-leave-student": ("휴학 중 계절학기 수강 가능 여부",),
    "status-startup-leave": ("창업휴학의 허용 기간·횟수·서류",),
    "tuition-readmission-fee": ("재입학금의 구체적 금액",),
    "multi-cancel": ("다전공 포기 신청 절차·기한",),
    "etc-office-phone-ingenium": ("자율전공학부 행정지원 부서의 연락처",),
    "exchange-credit-transfer-apply": ("학점교류 신청 기간과 KLAS 신청 메뉴 경로",),
    "exchange-credit-transfer-summer": ("타대 계절학기 학점교류와 본교 계절수업을 함께 들을 때",),
    "scholar-staff-children": ("대학교직원·광운산하교직원 직계자녀 장학금, 재난장학금, 프론티어장학금의 선발 기준",),
    "scholar-national-exam": ("국가고시장학금 1종 대상 시험 목록",),
    "scholar-clawback-refund": ("장학금 수혜자가 휴학·자퇴할 때 받은 장학금을 반납해야 하는지",),
    "cert-kiosk-location": ("증명서 자동발급기 설치 건물의 야간·주말 개방 시간",),
    "dorm-checkin-documents": ("기숙사 신청 기간·신청 사이트·제출 서류",),
    "dorm-contact": ("일반 학부 유학생의 기숙사 담당 부서",),
    "dorm-apply-how": ("행복기숙사 홈페이지 주소",),
    "library-contact": ("도서관 홈페이지 주소",),
    "library-seat-status-live": ("열람실별 실시간 좌석 정보 페이지의 주소",),
    "campus-sports-court-rental": ("풋살장·농구장 대여 신청 절차와 비용",),
    "campus-lost-and-found": ("분실물 보관·찾는 곳: 제공된 문서에 분실물 담당 부서나 절차가 없습니다",),
    "support-counseling-booking-hours": ("학생상담실 운영시간, 신청 방법", "학생상담실 상담 예약 방법·비용·운영시간",
                                         "학생상담실 상담 비용, 예약 방법, 운영시간"),
    "campus-health-center": ("보건실 운영시간은 문서에 없음",),
    "military-reserve-training-schedule": ("올해 예비군 훈련 일정·장소",),
    "tuition-military-leave-carryover": ("중간고사 이후에 군입대로 휴학하는 경우의 등록금",),
}
# starts of gap lines that restate another line of their category (checked by hand; the other line stays)
REPEATS = (
    "오후 셔틀이나 학교→역 방향 셔틀 운행 여부", "셔틀 시간표의 최종 갱신일", "계절학기 기간 셔틀 운행 여부",
    "학점교류 신청자격 중 35학점 요건이", "학위수여식 날짜는 문서에 없습니다", "KLAS 졸업사정 화면의 어학 항목 '대상' 표시가",
    "수업을 듣지 않고 졸업만 연기할 때 등록금", "함지마루 외 다른 학생식당·교직원식당", "함지마루의 저녁(석식)·주말·방학",
    "함지마루 외의 교내 식당·카페·편의점", "체력단련실(헬스장) 위치", "도서관 그룹스터디룸(집현전) 예약 방법",
    "휴학기간 연장 신청 방법과 기한", "개강 후 몇 주까지 질병휴학이 가능한지", "육아휴학을 KLAS 온라인으로",
    "군 전역자 구비서류를 보낼 이메일 주소", "자율전공학부의 학과 진입·주전공 신청 방법(메뉴 경로)과 선택 불가 학과 목록",
    "교환학생 장학금·지원금 여부", "부전공·복수전공 취소 신청의 구체적인 날짜", "2026학년도 기준 학생증 발급대상",
    "실물 카드 없이 모바일 학생증만 발급하는 방법", "Office 365 가입 신청 방법·비용", "중앙동아리 가입 시기와 방법은 여전히",
    "신규 동아리 등록·중앙동아리 승격 요건", "동아리방 신규 배정 절차는", "열람실 좌석 예약·배정 방법(앱/키오스크 등)",
)
MEMO = re.compile(r"기존\s*(항목|entry)|새\s*(항목|entry)을?\s*만들지|새로\s*쓰지\s*않|이미\s*(답하|다루)|별도\s*항목을\s*만들지")
DUPLICATE = 0.75
STOCK = re.compile(r"\([^()]*\)|\d{2,3}-\d{3,4}-\d{4}(~\d)?|제공(된|한)?|문서|자료|에는?|없(음|습니다|어|으며)|명시|"
                   r"나와 있지 않|확인(이)? 필요(합니다)?|확인되지 않|않습니다|여부|구체(적|적인)?")


def _bigrams(text: str) -> set[str]:
    s = re.sub(r"[^0-9a-z가-힣]", "", STOCK.sub(" ", text.lower()))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _unmemo(line: str) -> str | None:
    """The line without the writer's memo, or None when nothing but the memo is left."""
    line = re.sub(r"\s*\([^()]*\)", lambda m: "" if MEMO.search(m.group(0)) else m.group(0), line).strip()
    if not MEMO.search(line):
        return line
    if "다만 " in line:
        return line.split("다만 ", 1)[1].strip()
    return None


def clean(gaps: dict[str, list[str]], entry_ids: set[str]) -> dict[str, list[str]]:
    answered = tuple(p for eid, starts in ANSWERED.items() if eid in entry_ids for p in starts)
    out: dict[str, list[str]] = {}
    for cat, lines in gaps.items():
        kept: list[str] = []
        for line in lines:
            if line.startswith(answered) or line.startswith(REPEATS):
                continue
            if (line := _unmemo(line)) is None:
                continue
            grams = _bigrams(line)
            for i, other in enumerate(kept):
                theirs = _bigrams(other)
                if grams and theirs and len(grams & theirs) / min(len(grams), len(theirs)) >= DUPLICATE:
                    kept[i] = max(other, line, key=len)
                    break
            else:
                kept.append(line)
        out[cat] = kept
    return out


def main() -> None:
    from kbcommon import KNOWLEDGE, dump_json

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    path = KNOWLEDGE / "faq.json"
    faq = json.loads(path.read_text(encoding="utf-8"))
    before = faq["gaps"]
    after = clean(before, {e["id"] for e in faq["entries"]})
    for cat in before:
        print(f"{cat}: {len(before[cat])} -> {len(after[cat])}")
        if args.check:
            for line in before[cat]:
                if line not in after[cat]:
                    print("   -", line[:120])
    print(f"total: {sum(map(len, before.values()))} -> {sum(map(len, after.values()))}")
    if args.check:
        return
    faq["gaps"] = after
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")  # atomic: readers never see half a file
    dump_json(tmp, faq)
    os.replace(tmp, path)


if __name__ == "__main__":
    main()
