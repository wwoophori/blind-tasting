"""테이스팅 설문 분석 대시보드 — 파일을 올리면 결과가 한 페이지에 모두 나온다."""
import glob
import hashlib
import importlib
import os
import re
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import analysis as A

st.set_page_config(page_title="테이스팅 리포트", page_icon="🥃", layout="wide")

STAGE_COLORS = {"nose": "#C9A227", "palate": "#B5532F", "finish": "#5B3A29"}


def _load_latest_analysis() -> str:
    """analysis.py가 바뀌었으면 다시 불러온다.
    Streamlit은 app.py만 새로 읽고, 한 번 불러온 analysis.py는 서버가 재시작될 때까지 예전 것을 쓰기 때문."""
    current = hashlib.md5(Path(A.__file__).read_bytes()).hexdigest()
    if getattr(A, "SOURCE_HASH", None) != current:
        importlib.reload(A)
    return current


# 분석 코드가 바뀌면 이 값도 바뀌어서, 예전 코드로 만든 캐시 결과를 다시 쓰지 않는다
ANALYSIS_VERSION = _load_latest_analysis()


@st.cache_data(show_spinner="분석 중…")
def analyze(files: tuple, zero_is_blank: bool, version: str):
    sheets, notes = A.load_workbook(list(files))
    return A.run_all(sheets, zero_is_blank), notes, sorted(sheets)


FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",   # Streamlit Cloud (packages.txt: fonts-nanum)
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "C:/Windows/Fonts/malgunbd.ttf", "C:/Windows/Fonts/malgun.ttf",  # 윈도우에서 직접 실행할 때
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",                     # 맥에서 직접 실행할 때
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
]


def korean_font() -> str | None:
    for f in FONT_CANDIDATES:
        if os.path.exists(f):
            return f
    hits = glob.glob("/usr/share/fonts/**/*[Nn]anum*.ttf", recursive=True)
    return hits[0] if hits else None


# 워드클라우드 글자색: 흰 배경에서 잘 보이게 노란색만 진하게
WORD_COLORS = A.FLAVOR_COLORS | {"citrus": "#E0A800"}


@st.cache_data(show_spinner=False)
def wordcloud_image(words: tuple, font: str):
    from wordcloud import WordCloud
    freq = {w: n for w, (n, _) in words}
    color = {w: WORD_COLORS.get(f, "#555555") for w, (_, f) in words}
    wc = WordCloud(font_path=font, width=700, height=450, background_color="white",
                   prefer_horizontal=1.0, min_font_size=12, max_font_size=110,
                   relative_scaling=0.5, margin=6, random_state=1)
    wc.generate_from_frequencies(freq)
    wc.recolor(color_func=lambda word, **_: color.get(word, "#555555"))
    return wc.to_image()


DECISION_COLORS = {"산다": "#00BF63", "고민": "#F5C518", "안산다": "#FF3131", "기타/무응답": "#B0B0B0"}
PERSON_SVG = (
    '<svg viewBox="-1 0 26 48" width="{w}" height="{h}" fill="{c}" aria-hidden="true">'
    '<circle cx="12" cy="6" r="5.5"/>'
    '<path d="M5 13h14a3 3 0 0 1 3 3l2.2 11a1.6 1.6 0 0 1-3.1.7L18.5 19v26a2.5 2.5 0 0 1-5 0V31h-3v14'
    'a2.5 2.5 0 0 1-5 0V19l-2.6 8.7a1.6 1.6 0 0 1-3.1-.7L2 16a3 3 0 0 1 3-3z"/></svg>'
)


def purchase_pictogram(dist: pd.Series) -> str:
    """사람 아이콘 1개 = 응답자 1명. 산다/고민/안산다 묶음마다 위에 이름과 인원."""
    total = int(dist.sum())
    w = 42 if total <= 16 else 34 if total <= 24 else 26 if total <= 40 else 18   # 인원이 많으면 아이콘을 작게
    h = round(w * 48 / 26)
    groups = []
    for label, n in dist.items():
        n = int(n)
        if n == 0:
            continue
        color = DECISION_COLORS.get(label, "#B0B0B0")
        icons = "".join(PERSON_SVG.format(w=w, h=h, c=color) for _ in range(n))
        groups.append(
            f'<div style="flex:{n} 1 0;min-width:{max(2, min(n, 3)) * (w + 4)}px;text-align:center">'
            f'<div style="font-size:1.5rem;font-weight:700;line-height:1.2">{label}</div>'
            f'<div style="color:{color};font-weight:700;margin-bottom:8px">'
            f'{n}명 <span style="color:#888;font-weight:400">({n / total * 100:.0f}%)</span></div>'
            f'<div style="display:flex;flex-wrap:wrap;justify-content:center;gap:4px">{icons}</div></div>'
        )
    return (
        f'<div style="font-family:inherit;margin:4px 0 20px">'
        f'<div style="display:flex;flex-wrap:wrap;gap:28px;align-items:flex-end">{"".join(groups)}</div></div>'
    )


def price_charts(ev: dict):
    """A: 응답자별 희망가 → 리미트 덤벨,  B: 가격별 구매 가능 비율 곡선."""
    ppl = ev["people"].dropna(subset=["희망가", "리미트"], how="all").copy()
    if ppl.empty:
        return
    order = {k: i for i, k in enumerate(DECISION_COLORS)}
    ppl["_o"] = ppl["구매의사"].map(order)
    ppl = ppl.sort_values(["_o", "리미트"], ascending=[True, False])
    ppl["이름"] = "응답자 " + ppl["응답자"].astype(str)
    xmax = float(ppl[["희망가", "리미트"]].max().max()) * 1.12

    st.markdown("**얼마까지 낼 생각인가** · ● 구매희망가 → ■ 가격 리미트")
    fig = go.Figure()
    for _, r in ppl.iterrows():
        xs = [v for v in (r["희망가"], r["리미트"]) if pd.notna(v)]
        if len(xs) == 2:
            fig.add_scatter(x=xs, y=[r["이름"]] * 2, mode="lines", opacity=0.45, showlegend=False,
                            line=dict(color=DECISION_COLORS[r["구매의사"]], width=4), hoverinfo="skip")
    for label, color in DECISION_COLORS.items():
        g = ppl[ppl["구매의사"] == label]
        if g.empty:
            continue
        for col, sym in [("희망가", "circle"), ("리미트", "square")]:
            gg = g.dropna(subset=[col])
            fig.add_scatter(x=gg[col], y=gg["이름"], mode="markers", name=f"{label} · {col}",
                            marker=dict(color=color, size=12, symbol=sym),
                            hovertemplate=f"%{{y}} · {label}<br>{col} %{{x:,.0f}}원<extra></extra>")
    for col, pos in [("희망가", "top left"), ("리미트", "top right")]:
        m = ppl[col].mean()
        if pd.notna(m):
            fig.add_vline(x=m, line_dash="dash", line_color="#888", line_width=1.5,
                          annotation_text=f"{col} 평균 {m:,.0f}원", annotation_position=pos,
                          annotation_font_color="#666")
    fig.update_layout(yaxis=dict(autorange="reversed", categoryorder="array", categoryarray=list(ppl["이름"])),
                      xaxis=dict(range=[0, xmax], tickformat=",", ticksuffix="원"),
                      legend=dict(orientation="h", y=-0.08, yanchor="top"))
    show(fig, 140 + 30 * len(ppl), margin=dict(l=10, r=10, t=40, b=60))

    dm = ev["demand"]
    if dm:
        st.markdown("**이 가격이면 몇 %가 살 수 있나** · 가격 리미트가 그 가격 이상인 응답자 비율")
        fig = go.Figure(go.Scatter(
            x=dm["prices"], y=dm["pct"], line_shape="hv", fill="tozeroy",
            line=dict(color="#257de0", width=3), fillcolor="rgba(37,125,224,0.12)",
            hovertemplate="%{x:,.0f}원이면 %{y:.0f}%<extra></extra>"))
        fig.add_scatter(x=[dm["best_price"]], y=[dm["best_pct"]], mode="markers+text",
                        marker=dict(size=14, color="#257de0"), textposition="middle right",
                        text=[f"  예상 매출 최대: {dm['best_price']:,.0f}원 ({dm['best_pct']:.0f}%)"],
                        hoverinfo="skip")
        fig.update_layout(showlegend=False, xaxis=dict(tickformat=",", ticksuffix="원"),
                          yaxis=dict(range=[0, 105], ticksuffix="%"))
        show(fig, 340, margin=dict(l=10, r=10, t=20, b=10))
        st.caption(f"리미트 응답 {dm['n']}명 기준. '예상 매출 최대'는 가격 × 살 수 있는 비율이 가장 큰 지점이에요. "
                   "응답자가 적으면 한 명 차이로 크게 움직이니 대략적인 범위로 보세요.")


def won(v) -> str:
    return "—" if pd.isna(v) else f"{v:,.0f}원"


def show(fig, height=380, margin=None):
    fig.update_layout(height=height, margin=margin or dict(l=10, r=10, t=70, b=10),
                      title=dict(y=0.98, yanchor="top"),
                      legend=dict(orientation="h", y=1.0, yanchor="bottom", x=0, traceorder="normal"))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


# ─────────────────────────── 사이드바: 업로드 ───────────────────────────
with st.sidebar:
    st.header("🥃 설문 파일 올리기")
    uploads = st.file_uploader(
        "엑셀(.xlsx) 1개, 또는 시트별 CSV 여러 개",
        type=["xlsx", "xlsm", "csv"],
        accept_multiple_files=True,
        help="CSV는 파일 이름 끝이 시트 이름이어야 해요. 예: 맥15_nose.csv, 맥15_nose_sum.csv, 맥15_종합평가.csv",
    )
    default_name = ""
    if uploads:
        default_name = re.sub(r"(_?(nose|palate|finish)(_sum)?|_?종합평가)?\.(xlsx|xlsm|csv)$", "",
                              uploads[0].name, flags=re.I)
    whisky = st.text_input("위스키 이름", value=default_name)
    zero_is_blank = st.toggle(
        "맛·바디감·길이에서 0을 무응답으로 보기", value=False,
        help="선호도는 항상 0을 무응답으로 빼요. 맛 프로필·바디감·피니시 길이에서도 0이 '안 적음'이라면 켜세요.",
    )

if not uploads:
    st.title("🥃 테이스팅 리포트")
    st.info("왼쪽에서 설문 엑셀 파일을 올리면 분석 결과가 이 페이지에 한 번에 나와요.")
    st.markdown(
        "**필요한 시트:** `nose`, `nose_sum`, `palate`, `palate_sum`, `finish`, `finish_sum`, `종합평가`  \n"
        "시트가 일부 없으면 그 부분만 빼고 보여줘요."
    )
    st.stop()

files = tuple((f.name, f.getvalue()) for f in uploads)
try:
    res, notes, found = analyze(files, zero_is_blank, ANALYSIS_VERSION)
except Exception as e:  # 파일 형식이 예상과 다를 때 화면에 원인을 보여줌
    st.error(f"파일을 분석하지 못했어요: {e}")
    st.stop()

st.title(f"🥃 {whisky or '테이스팅'} 리포트")
for n in notes:
    st.warning(n)

with st.sidebar:
    st.divider()
    st.download_button("📥 결과 전체를 엑셀로 받기", A.results_to_excel(res),
                       file_name=f"{whisky or 'tasting'}_분석결과.xlsx", width="stretch")
    st.caption("읽은 시트: " + ", ".join(found))

stages = res["stages"]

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
    st.markdown(purchase_pictogram(ev["decision_dist"]), unsafe_allow_html=True)

    price_charts(ev)
    with st.expander("가격 숫자로 보기"):
        pt = ev["price_table"].copy()
        for c in ["최소", "최대", "평균"]:
            pt[c] = pt[c].map(won)
        st.caption("0원은 무응답으로 제외")
        st.dataframe(pt, hide_index=True, width="stretch")
    if ev["unknown_decisions"]:
        st.warning("구매의사에서 산다/고민/안산다로 분류 못 한 응답: " + ", ".join(ev["unknown_decisions"]))

# ─────────────────────────── 2. 향미 강도 ───────────────────────────
if "intensity_df" in res:
    st.divider()
    st.subheader("향미 강도 합계")
    idf = res["intensity_df"].reindex(A.FLAVOR_ORDER)
    fig = go.Figure()
    for s in idf.columns:
        fig.add_bar(x=idf.index, y=idf[s], name=A.STAGES[s]["label"], marker_color=STAGE_COLORS[s])
    total = idf.sum(axis=1)
    fig.add_scatter(x=idf.index, y=total, mode="text", text=[f"{v:.0f}" for v in total],
                    textposition="top center", showlegend=False, hoverinfo="skip")
    fig.update_layout(barmode="stack", title="전체 (노즈 + 팔레트 + 피니시)",
                      yaxis=dict(range=[0, total.max() * 1.15 if total.max() else 1]))
    show(fig, 420)

    cols = st.columns(len(idf.columns))
    for c, s in zip(cols, idf.columns):
        with c:
            v = idf[s]
            fig = go.Figure(go.Bar(x=v.index, y=v.values, text=[f"{x:.0f}" for x in v.values],
                                   textposition="outside",
                                   marker_color=[A.FLAVOR_COLORS[f] for f in v.index]))
            fig.update_layout(title=A.STAGES[s]["label"], xaxis_tickangle=-60,
                              yaxis=dict(range=[0, v.max() * 1.2 if v.max() else 1]))
            show(fig, 340)

# ─────────────────────────── 3. 맛 프로필 ───────────────────────────
taste_stages = {s: r for s, r in stages.items() if r["taste"] is not None}
if taste_stages:
    st.divider()
    st.subheader("맛 프로필")
    cols = st.columns(len(taste_stages))
    for c, (s, r) in zip(cols, taste_stages.items()):
        with c:
            t = r["taste"]
            labels = A.TASTE_KO[: len(t)]
            fig = go.Figure(go.Scatterpolar(
                r=list(t.values) + [t.values[0]], theta=labels + [labels[0]],
                fill="toself", opacity=0.7, line_color=STAGE_COLORS[s], fillcolor=STAGE_COLORS[s],
                text=[f"{v:.2f}" for v in t.values] + [f"{t.values[0]:.2f}"],
                mode="lines+markers", hovertemplate="%{theta}: %{text}<extra></extra>",
            ))
            fig.update_layout(title=A.STAGES[s]["label"], showlegend=False,
                              polar=dict(radialaxis=dict(range=[0, 5], dtick=1, angle=90, tickfont_size=10),
                                         angularaxis=dict(rotation=90, direction="clockwise")))
            show(fig, 420, margin=dict(l=60, r=60, t=60, b=40))
            if r["extra"]:
                label, mean, n = r["extra"]
                st.metric(label, f"{mean:.2f}", help=f"응답 {n}개 평균")
    with st.expander("맛 프로필 숫자로 보기"):
        tdf = pd.DataFrame({A.STAGES[s]["label"]: r["taste"].values for s, r in taste_stages.items()},
                           index=A.TASTE_KO[:7]).round(2)
        st.dataframe(tdf, width="stretch")
    if not zero_is_blank:
        st.caption("평균 점수(0~5). 0도 점수로 넣어 평균을 냈어요. 0이 '안 적음'이면 사이드바 토글을 켜세요.")

# ─────────────────────────── 4. 향미 선호도 ───────────────────────────
if stages:
    st.divider()
    st.subheader("향미 선호도")
    st.caption("1~5점 응답만 집계 (0은 무응답). 칸 안 숫자는 평균, 괄호는 응답 수예요. 응답 수가 적은 칸은 참고만 하세요.")
    left, right = st.columns([1.5, 1])
    with left:
        mean = pd.DataFrame({A.STAGES[s]["label"]: r["pref"].set_index("향미")["평균"] for s, r in stages.items()})
        cnt = pd.DataFrame({A.STAGES[s]["label"]: r["pref"].set_index("향미")["응답 수"] for s, r in stages.items()})
        mean, cnt = mean.reindex(A.FLAVOR_ORDER), cnt.reindex(A.FLAVOR_ORDER)
        text = [[("" if pd.isna(m) else f"{m:.1f} ({int(n)})") for m, n in zip(mr, nr)]
                for mr, nr in zip(mean.values, cnt.values)]
        fig = go.Figure(go.Heatmap(
            z=mean.values, x=mean.columns, y=mean.index, text=text, texttemplate="%{text}",
            colorscale="RdYlGn", zmin=1, zmax=5, xgap=2, ygap=2,
            colorbar=dict(title="평균", tickvals=[1, 2, 3, 4, 5]),
            hovertemplate="%{y} · %{x}<br>%{text}<extra></extra>",
        ))
        fig.update_layout(title="향미별 평균 점수", yaxis=dict(autorange="reversed"))
        show(fig, 560)
    with right:
        fig = go.Figure()
        labels = [A.STAGES[s]["label"] for s in stages]
        for key, color in [("긍정(4~5)", "#2E7D32"), ("중립(3)", "#BDBDBD"), ("부정(1~2)", "#C62828")]:
            vals = [stages[s]["ratio"][key] for s in stages]
            fig.add_bar(y=labels, x=vals, name=key, orientation="h", marker_color=color,
                        text=[f"{v:.0f}%" for v in vals], textposition="inside")
        fig.update_layout(barmode="stack", title="긍정 / 중립 / 부정 비율",
                          xaxis=dict(range=[0, 100], ticksuffix="%"), yaxis=dict(autorange="reversed"))
        show(fig, 300)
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
    font = korean_font()
    if font is None:
        st.info("한글 폰트를 찾지 못해 워드클라우드를 건너뛰었어요. 저장소에 packages.txt(fonts-nanum)가 있는지 확인해 주세요.")
    else:
        st.caption("코멘트가 많이 나올수록 크게, 색은 그 코멘트가 달린 향미 계열이에요. "
                   "🟢 허브·플로럴 🔴 과일·단맛·베리 🟡 시트러스 🟤 유제품·곡물·세이버리 ⚫ 스파이스·피트·우디·케미컬")
        cols = st.columns(len(word_stages))
        for c, (s, words) in zip(cols, word_stages.items()):
            with c:
                st.markdown(f"**{A.STAGES[s]['label']}**")
                st.image(wordcloud_image(tuple(sorted(words.items())), font), width="stretch")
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
