"""Canva 영상 자료(13쪽 덱)에 넣을 값 묶음.

분석 결과(build_facts)에서 덱의 각 쪽에 들어갈 숫자와 글자를 그대로 뽑아 둔다.
이 파일을 Claude에게 주면, 지난 품목 덱을 복제한 사본에 1·4~7·11~13쪽을 한 번에 반영한다.
"""
import json
import math

# 덱 막대그래프의 향미 순서와 색 (4~6쪽)
DECK_FLAVORS = [
    ("herb", "허브", "#4CAF50"), ("floral", "플로럴", "#81C784"), ("grassy", "그래시", "#2E7D32"),
    ("fruits", "과일", "#EF5350"), ("natural sweets", "천연당류", "#E57373"),
    ("artificial sweet", "가공당류", "#C62828"), ("berries", "베리", "#AD1457"),
    ("citrus", "시트러스", "#FFEB3B"), ("dairy", "유제품", "#A1887F"), ("cereal", "시리얼", "#8D6E63"),
    ("savory", "세이버리", "#5D4037"), ("spice", "향신료", "#616161"), ("peat", "피트", "#424242"),
    ("woody", "우디", "#212121"), ("chemical", "케미컬", "#000000"),
]
TASTE_ORDER = ["단맛", "쓴맛", "짠맛", "신맛", "감칠맛", "매운맛", "떫은맛"]   # 레이더: 위에서 시계 방향
EXTRA_MAX = {"palate": 6, "finish": 5}   # 바디감 0~6, 피니시 길이 0~5 (덱 눈금)
PRICE_AXIS_MAX = 1_000_000              # 11쪽 축: ₩0 ~ ₩1,000,000

GUIDE = (
    "이 파일은 블라인드 테이스팅 영상 자료(Canva, 13쪽, 1920×1080)에 넣을 값이다. "
    "지난 품목의 덱을 복제한 사본에만 반영하고 원본은 건드리지 않는다. "
    "글자 값은 '적을_글자'를 그대로 쓰고, 막대 길이는 '값'과 '눈금_최대'의 비율로 정한다. "
    "'직접_입력' 항목은 사람이 쓰는 칸이므로 '(직접 입력)'으로 비워 둔다. "
    "2~3쪽(노트 사진), 8~9쪽(E-NOSE), 10쪽(주성분분석)은 이 파일에 없다."
)


def _won(v) -> str:
    return f"{int(v):,}"


def _round_k(v) -> int:
    """천 원 단위 반올림 (덱 표기 방식)."""
    return int(round(v / 1000.0)) * 1000


def _price_rows(facts):
    rows = {r["구분"]: r for r in facts.get("purchase", {}).get("price_stats", [])}
    order = [  # 11쪽 막대 순서 (위 → 아래)
        ("가격 리미트 ('안산다' 제외)", "가격리미트 (안산다 제외)평균", "빨강"),
        ("가격 리미트 (전체)", "가격리미트 평균", "분홍"),
        ("구매희망가 (전체)", "구매희망가 평균", "하늘"),
        ("구매희망가 ('안산다' 제외)", "구매희망가(안산다 제외) 평균", "파랑"),
    ]
    out = []
    for key, label, color in order:
        r = rows.get(key)
        if not r or r.get("평균") is None:
            out.append({"구분": key, "막대색": color, "값_없음": True})
            continue
        mean_k = _round_k(r["평균"])
        out.append({
            "구분": key, "막대색": color, "응답_수": r["응답 수"],
            "최소": r["최소"], "최대": r["최대"], "평균": r["평균"],
            "막대_시작_비율": round(r["최소"] / PRICE_AXIS_MAX, 4),
            "막대_끝_비율": round(r["최대"] / PRICE_AXIS_MAX, 4),
            "범위_글자": f"\\{_won(r['최소'])}~ {_won(r['최대'])}",
            "평균_글자": f"{label}: {_won(mean_k)}원",
        })
    return out


def build_canva_values(facts: dict, test_no: str | None = None) -> dict:
    meta = facts.get("meta", {})
    stages = facts.get("stages", {})
    overall = facts.get("overall", {})
    purchase = facts.get("purchase", {})
    pref = facts.get("preference_overall", {}).get("stage_average_pct", {})

    # ── 1쪽 표지
    pos, neu, neg = (pref.get("긍정(4~5)"), pref.get("중립(3)"), pref.get("부정(1~2)"))
    limit_all = next((r for r in purchase.get("price_stats", []) if r["구분"] == "가격 리미트 (전체)"), None)
    limit_k = _round_k(limit_all["평균"]) if limit_all and limit_all.get("평균") is not None else None
    p01 = {
        "적을_글자": {
            "블라인드_번호": f"BLIND NO.{test_no}" if test_no else "(직접 입력)",
            "블라인드_가격": f"블라인드 가격: {_won(limit_k)}" if limit_k else "블라인드 가격: (직접 입력)",
            "긍정_비율": f"긍정 비율 {round(pos)}%" if pos is not None else "긍정 비율 (직접 입력)",
        },
        "3색_막대_비율": {"긍정": pos, "중립": neu, "부정": neg,
                       "색": {"긍정": "#38B6FF", "중립": "#FFDE59", "부정": "#FF5757"}},
        "기준": "블라인드 가격 = 가격 리미트 평균(0원 제외). 긍정 비율 = 노즈·팔레트·피니시 긍정 비율의 평균.",
    }

    # ── 4~6쪽 향미 강도 막대
    inten = {}
    biggest = 0
    for key in ("nose", "palate", "finish"):
        s = stages.get(key)
        if not s or "intensity" not in s:
            continue
        sums = {i["향미"]: i["합계"] for i in s["intensity"]}
        bars = [{"향미": ko, "값": int(round(sums.get(en, 0) or 0)), "색": color} for en, ko, color in DECK_FLAVORS]
        biggest = max([biggest] + [b["값"] for b in bars])
        inten[key] = {"쪽": {"nose": 4, "palate": 5, "finish": 6}[key], "막대": bars}
    scale = max(10, int(math.ceil(biggest / 10.0)) * 10)
    p04_06 = {"눈금_최대": scale, "부제": f"향미별 강도 합계 · 응답 {meta.get('respondents', '?')}명",
              "기준": "세 쪽 모두 같은 눈금(눈금_최대)을 쓴다.", "단계": inten}

    # ── 7쪽 맛 프로필 + 바디감·피니시 길이
    p07 = {"레이더_눈금_최대": 5, "축_순서": TASTE_ORDER}
    for key, label, line_color in (("palate", "바디감", "#C62828"), ("finish", "피니시 길이", "#2E7D32")):
        s = stages.get(key)
        if not s:
            continue
        taste = s.get("taste", {})
        extra = s.get("extra") or {}
        p07[key] = {
            "선색": line_color,
            "맛_평균": {t: taste.get(t, {}).get("mean") for t in TASTE_ORDER},
            "축_글자": [f"{t} {taste[t]['mean']:.2f}" for t in TASTE_ORDER if t in taste],
            label: {"값": extra.get("mean"), "눈금_최대": EXTRA_MAX[key],
                    "적을_글자": f"{extra['mean']:.2f}" if extra.get("mean") is not None else None},
        }

    # ── 11쪽 구매효용표
    score = purchase.get("purchase_score_pct")
    p11 = {
        "축": f"₩0 ~ ₩{_won(PRICE_AXIS_MAX)}",
        "막대": _price_rows(facts),
        "적을_글자": {
            "구매효용_0_지점": f"구매효용 “0” 지점: {_won(limit_k)}원" if limit_k else None,
            "비구매의사": f"*비구매의사 인원 {round(100 - score)}%" if score is not None else None,
        },
        "참고": {"구매_결정": purchase.get("decision_counts"), "구매의사_점수": score,
               "예상_매출_최대_가격": purchase.get("revenue_max_price")},
        "기준": "가격 0원은 무응답으로 제외. 0 지점 = 가격 리미트 평균. 비구매의사 = 100 − 구매의사 점수.",
    }

    # ── 12·13쪽
    sc = overall.get("scores", {})
    total = overall.get("total", {}).get("mean")
    p13 = {
        "적을_글자": {"평점_동그라미": str(round(total)) if total is not None else None},
        "단계별_점수": {"노즈": sc.get("nose", {}).get("mean"), "팔레트": sc.get("palate", {}).get("mean"),
                    "피니시": sc.get("finish", {}).get("mean"), "밸런스": sc.get("balance", {}).get("mean"),
                    "총점": total},
        "만점": {"노즈": 30, "팔레트": 30, "피니시": 30, "밸런스": 10, "총점": 100},
        "직접_입력": ["한줄평", "별점"],
    }

    return {
        "안내": GUIDE,
        "품목": {"번호": test_no, "위스키": meta.get("whisky"), "응답자_수": meta.get("respondents")},
        "1쪽_표지": p01,
        "4~6쪽_향미_강도": p04_06,
        "7쪽_맛_프로필": p07,
        "11쪽_구매효용표": p11,
        "12쪽_추천_비추천": {"직접_입력": ["추천", "비추천"]},
        "13쪽_NAVISCORE": p13,
        "이_파일에_없는_쪽": ["2~3쪽 노트 사진", "8~9쪽 E-NOSE", "10쪽 주성분분석"],
    }


def to_json(values: dict) -> str:
    return json.dumps(values, ensure_ascii=False, indent=2)
