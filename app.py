"""테이스팅 설문 분석 대시보드 — 파일을 올리면 결과가 한 페이지에 모두 나온다."""
import hashlib
import importlib
import re
from pathlib import Path

import pandas as pd
import streamlit as st

import analysis as A
import canva as V
import charts as C
import forms as F
import llm as L
import review as R

st.set_page_config(page_title="테이스팅 리포트", page_icon="🥃", layout="wide")


def _load_latest_modules() -> str:
    """바뀐 로컬 모듈(analysis/canva/charts/forms/llm/review)을 다시 불러온다.
    Streamlit은 app.py만 새로 읽고, 한 번 불러온 다른 .py 파일은 서버가 재시작될 때까지 예전 것을 쓰기 때문."""
    hashes = []
    for m in (A, V, C, F, L, R):   # analysis를 먼저 (charts·review가 쓰므로)
        current = hashlib.md5(Path(m.__file__).read_bytes()).hexdigest()
        if getattr(m, "_loaded_hash", None) != current:
            importlib.reload(m)
            m._loaded_hash = current
        hashes.append(current)
    return "".join(hashes)


# 코드가 바뀌면 이 값도 바뀌어서, 예전 코드로 만든 캐시 결과를 다시 쓰지 않는다
ANALYSIS_VERSION = _load_latest_modules()


@st.cache_data(show_spinner="구글폼 응답을 변환하는 중…")
def convert_form(data: bytes, version: str):
    """구글폼 CSV 전체 → 시트 10장 (모든 품목). 예전 변환 프로그램(ver2)과 같은 결과."""
    return F.convert(F.read_form_csv(data))


def find_form_csv(files: tuple) -> bytes | None:
    """올린 파일 중 구글폼 원본 CSV가 있으면 그 내용을 돌려준다."""
    for name, data in files:
        if name.lower().endswith(".csv"):
            try:
                head = F.read_form_csv(data).head(0)
            except Exception:
                continue
            if F.is_form_csv(head):
                return data
    return None


def load_sheets(files: tuple, test_no: str | None, version: str):
    form = find_form_csv(files)
    if form is not None:
        return F.slice_test(convert_form(form, version), test_no), []
    return A.load_workbook(list(files))


@st.cache_data(show_spinner="분석 중…")
def analyze(files: tuple, test_no: str | None, zero_is_blank: bool, version: str):
    sheets, notes = load_sheets(files, test_no, version)
    return A.run_all(sheets, zero_is_blank), notes, sorted(sheets), sheets


@st.cache_data(show_spinner=False)
def wordcloud_image(words: tuple, font: str, version: str):
    return C.wordcloud_image(words, font)


@st.cache_data(show_spinner=False)
def visual_zip(files: tuple, test_no: str | None, whisky: str, version: str):
    sheets, _ = load_sheets(files, test_no, version)
    return C.build_visual_zip(A.run_all(sheets), whisky)


def won(v) -> str:
    return "—" if pd.isna(v) else f"{v:,.0f}원"


def _has_secrets() -> bool:
    """secrets.toml이 아예 없으면 st.secrets 접근 자체가 오류라서 미리 확인."""
    try:
        return len(st.secrets) > 0
    except Exception:
        return False


def show(fig, height=380, margin=None):
    fig.update_layout(height=height, margin=margin or dict(l=10, r=10, t=70, b=10),
                      title=dict(y=0.98, yanchor="top"),
                      legend=dict(orientation="h", y=1.0, yanchor="bottom", x=0, traceorder="normal"))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


# ─────────────────────────── 사이드바: 업로드 ───────────────────────────
with st.sidebar:
    st.header("🥃 설문 파일 올리기")
    uploads = st.file_uploader(
        "구글폼 응답 CSV, 또는 변환된 엑셀(.xlsx)",
        type=["xlsx", "xlsm", "csv"],
        accept_multiple_files=True,
        help="구글폼에서 내려받은 CSV를 그대로 올리면 품목 번호를 골라 바로 분석해요. "
             "예전처럼 변환된 엑셀이나 시트별 CSV(파일 이름 끝이 시트 이름)를 올려도 돼요.",
    )
    files = tuple((f.name, f.getvalue()) for f in uploads) if uploads else ()
    form_bytes = find_form_csv(files) if files else None
    test_no = None
    default_name = ""
    if form_bytes is not None:
        try:
            all_sheets = convert_form(form_bytes, ANALYSIS_VERSION)
        except Exception as e:
            st.error(f"구글폼 CSV를 변환하지 못했어요: {e}")
            st.stop()
        counts = F.test_numbers(all_sheets)
        options = list(counts.index)
        test_no = st.selectbox("품목 번호 (TEST No.)", options, index=len(options) - 1,
                               format_func=lambda t: f"{t} ({counts[t]}명)",
                               help="최근 품목이 맨 아래에 있어요. 위스키 이름은 아래 칸에 적어 주세요.")
        default_name = test_no
        with st.expander("변환된 엑셀 받기"):
            st.caption("예전 변환 프로그램(ver2)과 같은 형식이에요.")
            st.download_button("이 품목만", F.to_excel(F.slice_test(all_sheets, test_no)),
                               file_name=f"{test_no}.xlsx", width="stretch")
            st.download_button("모든 품목", F.to_excel(all_sheets), file_name="전체_변환.xlsx", width="stretch")
    elif uploads:
        default_name = re.sub(r"(_?(nose|palate|finish)(_sum)?|_?종합평가)?\.(xlsx|xlsm|csv)$", "",
                              uploads[0].name, flags=re.I)
    # 파일이 바뀌면 칸도 새로 만든다 (같은 key면 업로드 전 빈 값이 그대로 남음)
    whisky = st.text_input("위스키 이름", value=default_name, key=f"name::{test_no}::{default_name}")
    # 0 처리 기준: 선호도(1~5점)의 0은 무응답으로 빼고,
    # 맛 강도·바디감·피니시 길이의 0은 bool 시트대로 '느끼지 못함 = 0점'으로 평균에 넣는다.
    zero_is_blank = False

    st.divider()
    st.header("📝 대본 (선택)")
    script_file = st.file_uploader("대본 Word 파일 (.docx)", type=["docx"],
                                   help="올리면 분석 결과와 대조해서 첨삭 대본과 촬영용 대본을 만들 수 있어요.")
    style = st.text_area("촬영용 대본 스타일 요청 (선택)", placeholder="예: 진행자가 읽기 편한 구어체로, 문장은 짧게",
                         height=80)

if not uploads:
    st.title("🥃 테이스팅 리포트")
    st.info("왼쪽에서 구글폼 응답 CSV(또는 변환된 엑셀)를 올리면 분석 결과가 이 페이지에 한 번에 나와요.")
    st.markdown(
        "**필요한 시트:** `nose`, `nose_sum`, `palate`, `palate_sum`, `finish`, `finish_sum`, `종합평가`  \n"
        "시트가 일부 없으면 그 부분만 빼고 보여줘요."
    )
    st.stop()

try:
    res, notes, found, sheets = analyze(files, test_no, zero_is_blank, ANALYSIS_VERSION)
except Exception as e:  # 파일 형식이 예상과 다를 때 화면에 원인을 보여줌
    st.error(f"파일을 분석하지 못했어요: {e}")
    st.stop()

st.title(f"🥃 {whisky or '테이스팅'} 리포트")
for n in notes:
    st.warning(n)

with st.sidebar:
    st.divider()
    st.download_button("📥 결과 표 전체를 엑셀로 받기", A.results_to_excel(res),
                       file_name=f"{whisky or 'tasting'}_분석결과.xlsx", width="stretch")
    st.caption("읽은 시트: " + ", ".join(found))

stages = res["stages"]
base = whisky or "tasting"
facts = A.build_facts(res, sheets, whisky)
facts_json = A.facts_to_json(facts)
canva_json = V.to_json(V.build_canva_values(facts, test_no))

# ─────────────────────────── 0. 산출물 ───────────────────────────
with st.container(border=True):
    st.subheader("📦 산출물 받기")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**① 분석 결과 JSON** · 다른 AI에 그대로 넣어 쓰는 용도")
        st.download_button("📥 JSON 받기", facts_json.encode("utf-8"), file_name=f"{base}_분석결과.json",
                           mime="application/json", width="stretch")
    with c2:
        st.markdown("**② 시각화 자료** · 영상용 1920×1080 PNG + 확대 가능한 HTML")
        vkey = f"vis::{hash(files)}::{test_no}::{whisky}::{ANALYSIS_VERSION}"
        if st.button("🖼️ 시각화 ZIP 만들기", width="stretch", key="make_vis"):
            with st.spinner("그래프를 이미지로 바꾸는 중… (30초~1분)"):
                st.session_state[vkey] = visual_zip(files, test_no, whisky, ANALYSIS_VERSION)
        if vkey in st.session_state:
            zbytes, vnotes = st.session_state[vkey]
            for n in vnotes:
                st.warning(n)
            st.download_button("📥 시각화 ZIP 받기", zbytes, file_name=f"{base}_시각화.zip",
                               mime="application/zip", width="stretch")

    st.markdown("**③ 첨삭 대본 · ④ 촬영용 대본** · 대본을 분석 결과와 대조해서 AI가 고쳐요")
    provider, model = L.provider_info(st.secrets if _has_secrets() else {})
    if script_file is None:
        st.caption("왼쪽 사이드바에서 대본(.docx)을 올리면 실행할 수 있어요.")
    elif provider is None:
        st.warning("AI 키가 없어요. Streamlit Cloud의 **App settings → Secrets**에 "
                   "`ANTHROPIC_API_KEY = \"...\"` 또는 `GEMINI_API_KEY = \"...\"`를 넣어 주세요.")
    else:
        script_bytes = script_file.getvalue()
        rkey = f"rev::{hash((files, test_no, script_bytes, style, whisky))}::{ANALYSIS_VERSION}"
        if st.button(f"✍️ AI 검수 실행 ({'Claude' if provider == 'claude' else 'Gemini'} · {model})",
                     type="primary", width="stretch", key="run_review"):
            step = "1/3 분석 결과와 대본 대조"
            try:
                with st.status("대본 검수 중… (3~6분)", expanded=True) as status:
                    st.write("1/3 분석 결과와 대본을 대조하는 중…")
                    rv = R.run_review(st.secrets, facts_json, script_bytes, whisky)
                    step = "2/3 첨삭 대본 만들기"
                    st.write(f"2/3 첨삭 대본 만드는 중… (수정 {len(rv['edits'])}곳, 인사이트 {len(rv['insights'])}개)")
                    reviewed, log = R.build_reviewed_docx(script_bytes, rv)
                    # 촬영용 대본에서 문제가 생겨도 첨삭 대본은 받을 수 있게 먼저 저장
                    st.session_state[rkey] = dict(review=rv, log=log, reviewed=reviewed, md=None, final=None)
                    step = "3/3 촬영용 대본 쓰기"
                    st.write("3/3 촬영용 대본 쓰는 중…")
                    final_md = R.run_final(st.secrets, script_bytes, rv, facts_json, style)
                    st.session_state[rkey].update(md=final_md,
                                                  final=R.markdown_to_docx(final_md, f"{whisky} 촬영용 대본"))
                    status.update(label="검수 완료", state="complete", expanded=False)
            except Exception as e:
                st.error(f"AI 검수 중 문제가 생겼어요 ({step} 단계): {e}")
        if rkey in st.session_state:
            out = st.session_state[rkey]
            stem = re.sub(r"\.docx$", "", script_file.name, flags=re.I)
            d1, d2, d3 = st.columns(3)
            d1.download_button("📥 ③ 첨삭 대본 (.docx)", out["reviewed"], file_name=f"{stem}_검수.docx", width="stretch")
            if out["final"] is not None:
                d2.download_button("📥 ④ 촬영용 대본 (.docx)", out["final"], file_name=f"{stem}_촬영용.docx",
                                   width="stretch")
                d3.download_button("📥 ④ 촬영용 대본 (.md)", out["md"].encode("utf-8"), file_name=f"{stem}_촬영용.md",
                                   width="stretch")
            else:
                d2.caption("촬영용 대본은 아직 없어요. 다시 실행해 주세요.")
            log = pd.DataFrame(out["log"])
            if len(log):
                counts = log["판정"].value_counts()
                st.caption("수정 " + " · ".join(f"{k} {v}" for k, v in counts.items())
                           + ". Word에서 변경 내용 추적과 메모로 확인하세요.")
                with st.expander("수정 목록 보기"):
                    st.dataframe(log, hide_index=True, width="stretch")
                miss = log[log["반영"].isin(["못 찾음", "문단 메모"])]
                if len(miss):
                    st.caption(f"{len(miss)}곳은 원문을 정확히 찾지 못해 문단 메모로 넣었어요.")
            if out["md"]:
                with st.expander("촬영용 대본 미리보기"):
                    st.markdown(out["md"])

    st.markdown("**⑤ Canva 데이터 묶음** · 영상 자료 덱(1·4~7·11~13쪽)에 넣을 숫자와 글자")
    st.download_button("📥 Canva 데이터 받기", canva_json.encode("utf-8"), file_name=f"{base}_Canva데이터.json",
                       mime="application/json", width="stretch", key="dl_canva")
    st.caption("이 파일을 Claude에게 주고 \"지난 덱 복제해서 반영해 줘\"라고 하면 사본에 한 번에 넣어요. "
               "추천/비추천·한줄평·별점은 비워 둬요.")

# ─────────────────────────── 1. 종합평가 ───────────────────────────
if "eval" in res:
    ev = res["eval"]
    st.subheader("종합평가")
    st.caption(f"응답자 {ev['respondents']}명")
    sc = ev["scores"]
    cols = st.columns(len(sc) + 2)
    for c, (k, v) in zip(cols, sc.items()):
        c.metric(str(k).replace("_score", "").replace("_", " "), f"{v:.1f}")
    cols[-2].metric("총점", f"{ev['total']:.1f}", help="항목별 평균 점수의 합")
    cols[-1].metric("구매의사 점수", f"{ev['purchase_ratio']:.1f}%",
                    help="산다=1, 고민=0.7, 안산다=0 으로 계산한 평균")

    st.markdown(f"**구매의사** (응답 {int(ev['decision_dist'].sum())}명)")
    st.markdown(C.purchase_pictogram(ev["decision_dist"]), unsafe_allow_html=True)

    fig = C.price_dumbbell_fig(ev)
    if fig is not None:
        show(fig, 140 + 30 * fig._rows, margin=dict(l=10, r=10, t=70, b=40))
    fig = C.demand_fig(ev)
    if fig is not None:
        show(fig, 360)
        st.caption(f"리미트 응답 {ev['demand']['n']}명 기준. '예상 매출 최대'는 가격 × 살 수 있는 비율이 가장 큰 지점이에요. "
                   "응답자가 적으면 한 명 차이로 크게 움직이니 대략적인 범위로 보세요.")
    with st.expander("가격 숫자로 보기"):
        pt = ev["price_table"].copy()
        for c in ["최소", "최대", "평균"]:
            pt[c] = pt[c].map(won)
        st.caption("0원은 무응답으로 제외")
        st.dataframe(pt, hide_index=True, width="stretch")
    if ev["unknown_decisions"]:
        st.warning("구매의사에서 산다/고민/안산다로 분류 못 한 응답: " + ", ".join(ev["unknown_decisions"]))

# ─────────────────────────── 2. 향미 강도 ───────────────────────────
fig = C.intensity_total_fig(res)
if fig is not None:
    st.divider()
    st.subheader("향미 강도 합계")
    fig.update_layout(title="전체 (노즈 + 팔레트 + 피니시)")
    show(fig, 420)
    sfigs = C.intensity_stage_figs(res)
    cols = st.columns(len(sfigs))
    for c, (s, f) in zip(cols, sfigs.items()):
        with c:
            f.update_layout(title=A.STAGES[s]["label"])
            show(f, 340)

# ─────────────────────────── 3. 맛 프로필 ───────────────────────────
tfigs = C.taste_figs(res)
if tfigs:
    st.divider()
    st.subheader("맛 프로필")
    cols = st.columns(len(tfigs))
    for c, (s, f) in zip(cols, tfigs.items()):
        with c:
            f.update_layout(title=A.STAGES[s]["label"])
            show(f, 420, margin=dict(l=60, r=60, t=60, b=40))
            r = stages[s]
            if r["extra"]:
                label, mean, n = r["extra"]
                st.metric(label, f"{mean:.2f}", help=f"응답 {n}개 평균")
    with st.expander("맛 프로필 숫자로 보기"):
        tdf = pd.DataFrame({A.STAGES[s]["label"]: stages[s]["taste"].values for s in tfigs},
                           index=A.TASTE_KO[:7]).round(2)
        st.dataframe(tdf, width="stretch")
    st.caption("평균 점수(0~5). 0은 '느끼지 못함'으로 보고 0점으로 평균에 넣었어요.")

# ─────────────────────────── 4. 향미 선호도 ───────────────────────────
if stages:
    st.divider()
    st.subheader("향미 선호도")
    st.caption("1~5점 응답만 집계 (0은 무응답). 칸 안 숫자는 평균, 괄호는 응답 수예요. 응답 수가 적은 칸은 참고만 하세요.")
    left, right = st.columns([1.5, 1])
    with left:
        fig = C.preference_heatmap_fig(res)
        fig.update_layout(title="향미별 평균 점수")
        show(fig, 560)
    with right:
        show(C.preference_ratio_fig(res), 300)
        st.caption(" · ".join(f"{A.STAGES[s]['label']} {stages[s]['ratio']['전체 응답']}개"
                              for s in stages) + " 응답 기준")

    with st.expander("단계별 선호도 표 보기"):
        cols = st.columns(len(stages))
        for c, (s, r) in zip(cols, stages.items()):
            c.markdown(f"**{A.STAGES[s]['label']}**")
            c.dataframe(r["pref"], hide_index=True, width="stretch", height=565)

# ─────────────────────────── 5. 코멘트 ───────────────────────────
st.divider()
st.subheader("코멘트")
word_stages = {s: r["words"] for s, r in stages.items() if r["words"]}
if word_stages:
    font = C.korean_font()
    if font is None:
        st.info("한글 폰트를 찾지 못해 워드클라우드를 건너뛰었어요. 저장소에 packages.txt(fonts-nanum)가 있는지 확인해 주세요.")
    else:
        st.caption("코멘트가 많이 나올수록 크게, 색은 그 코멘트가 달린 향미 계열이에요. "
                   "🟢 허브·플로럴 🔴 과일·단맛·베리 🟡 시트러스 🟤 유제품·곡물·세이버리 ⚫ 스파이스·피트·우디·케미컬")
        cols = st.columns(len(word_stages))
        for c, (s, words) in zip(cols, word_stages.items()):
            with c:
                st.markdown(f"**{A.STAGES[s]['label']}**")
                st.image(wordcloud_image(tuple(sorted(words.items())), font, ANALYSIS_VERSION), width="stretch")
        st.write("")
neg = [r["negatives"] for r in stages.values() if len(r["negatives"])]
if neg:
    st.markdown("**낮은 점수(1~2점)를 준 향미와 그 향미에 남긴 코멘트**")
    neg = pd.concat(neg)
    if st.checkbox("코멘트를 남긴 것만 보기", value=True):
        neg = neg[neg["그 향미에 남긴 코멘트"] != "(코멘트 없음)"]
    st.dataframe(neg, hide_index=True, width="stretch")

ct = res["comments"]
text_cols = [c for c in ct.columns if c not in ("번호", "향미")]
ct = ct[(ct[text_cols] != "").any(axis=1)] if text_cols else ct
if len(ct):
    with st.expander("향미별 전체 코멘트", expanded=True):
        st.dataframe(ct, hide_index=True, width="stretch")
