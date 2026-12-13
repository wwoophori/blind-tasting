"""그래프 모음 — 앱 화면과 영상용 이미지 내보내기가 같은 그래프를 쓴다."""
from __future__ import annotations

import base64
import glob
import io
import os
import zipfile

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

import analysis as A

STAGE_COLORS = {"nose": "#C9A227", "palate": "#B5532F", "finish": "#5B3A29"}
DECISION_COLORS = {"산다": "#00BF63", "고민": "#F5C518", "안산다": "#FF3131", "기타/무응답": "#B0B0B0"}
WORD_COLORS = A.FLAVOR_COLORS | {"citrus": "#E0A800"}   # 흰 배경에서 노란색만 진하게
VIDEO_W, VIDEO_H = 1920, 1080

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


def won(v) -> str:
    return "—" if pd.isna(v) else f"{v:,.0f}원"


# ─────────────────────────── 종합평가 ───────────────────────────
def scores_fig(ev: dict) -> go.Figure:
    keys = ["nose", "palate", "finish", "balance"]
    labels = ["노즈", "팔레트", "피니시", "밸런스"]
    vals = list(ev["scores"].values)
    pct = [v / A.SCORE_MAX[k] * 100 for k, v in zip(keys, vals)]
    text = [f"{v:.2f} / {A.SCORE_MAX[k]}" for k, v in zip(keys, vals)]
    fig = go.Figure(go.Bar(x=labels, y=pct, text=text, textposition="outside",
                           marker_color=[STAGE_COLORS["nose"], STAGE_COLORS["palate"], STAGE_COLORS["finish"], "#7A7A7A"]))
    fig.update_layout(title=f"항목별 점수 (만점 대비 %) · 총점 {ev['total']:.2f} / 100",
                      yaxis=dict(range=[0, 110], ticksuffix="%"), showlegend=False)
    return fig


PERSON_SVG = (
    '<svg viewBox="-1 0 26 48" width="{w}" height="{h}" fill="{c}" aria-hidden="true">'
    '<circle cx="12" cy="6" r="5.5"/>'
    '<path d="M5 13h14a3 3 0 0 1 3 3l2.2 11a1.6 1.6 0 0 1-3.1.7L18.5 19v26a2.5 2.5 0 0 1-5 0V31h-3v14'
    'a2.5 2.5 0 0 1-5 0V19l-2.6 8.7a1.6 1.6 0 0 1-3.1-.7L2 16a3 3 0 0 1 3-3z"/></svg>'
)


def purchase_pictogram(dist: pd.Series) -> str:
    """사람 아이콘 1개 = 응답자 1명 (HTML). 산다/고민/안산다 묶음마다 위에 이름과 인원."""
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


def pictogram_png(dist: pd.Series, title: str = "구매의사") -> bytes | None:
    """영상용 사람 아이콘 그래프 (1920×1080 PNG)."""
    from PIL import Image, ImageDraw, ImageFont
    font_path = korean_font()
    if font_path is None:
        return None
    total = int(dist.sum())
    groups = [(lbl, int(n)) for lbl, n in dist.items() if int(n) > 0]
    img = Image.new("RGB", (VIDEO_W, VIDEO_H), "white")
    d = ImageDraw.Draw(img)
    f_title, f_lbl, f_cnt = (ImageFont.truetype(font_path, s) for s in (56, 64, 40))
    d.text((80, 60), f"{title} (응답 {total}명)", font=f_title, fill="#222")

    gap_group = 70
    per_row = max(10, min(total, 20))
    unit = int((VIDEO_W - 160 - gap_group * (len(groups) - 1)) / per_row)
    unit = min(unit, 120)
    cols = {lbl: max(1, round(n / total * per_row)) for lbl, n in groups}
    x = (VIDEO_W - (sum(cols.values()) * unit + gap_group * (len(groups) - 1))) / 2
    for lbl, n in groups:
        color = DECISION_COLORS.get(lbl, "#B0B0B0")
        c = cols[lbl]
        rows = -(-n // c)
        gw = c * unit
        cx = x + gw / 2
        d.text((cx, 260), lbl, font=f_lbl, fill="#222", anchor="ms")
        d.text((cx, 320), f"{n}명 ({n / total * 100:.0f}%)", font=f_cnt, fill=color, anchor="ms")
        ih = min(unit * 1.9, (VIDEO_H - 420) / rows)
        iw = ih / 1.9
        for k in range(n):
            r, col = divmod(k, c)
            ox = x + col * unit + (unit - iw) / 2
            oy = 380 + r * ih
            _person(d, ox, oy, iw, ih * 0.92, color)
        x += gw + gap_group
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _person(d, x, y, w, h, color):
    """사람 모양 (머리 + 몸통 + 팔 + 다리)."""
    hr = w * 0.24
    cx = x + w / 2
    d.ellipse([cx - hr, y, cx + hr, y + 2 * hr], fill=color)
    top = y + 2 * hr + h * 0.03
    tw = w * 0.56
    d.rounded_rectangle([cx - tw / 2, top, cx + tw / 2, top + h * 0.40], radius=w * 0.12, fill=color)
    aw = w * 0.13
    d.rounded_rectangle([cx - tw / 2 - aw * 1.15, top + h * 0.02, cx - tw / 2 - aw * 0.15, top + h * 0.34],
                        radius=aw / 2, fill=color)
    d.rounded_rectangle([cx + tw / 2 + aw * 0.15, top + h * 0.02, cx + tw / 2 + aw * 1.15, top + h * 0.34],
                        radius=aw / 2, fill=color)
    lw = tw * 0.42
    d.rounded_rectangle([cx - tw / 2, top + h * 0.35, cx - tw / 2 + lw, y + h], radius=lw / 2, fill=color)
    d.rounded_rectangle([cx + tw / 2 - lw, top + h * 0.35, cx + tw / 2, y + h], radius=lw / 2, fill=color)


def price_dumbbell_fig(ev: dict) -> go.Figure | None:
    """응답자별 구매희망가(●) → 가격 리미트(■)."""
    ppl = ev["people"].dropna(subset=["희망가", "리미트"], how="all").copy()
    if ppl.empty:
        return None
    order = {k: i for i, k in enumerate(DECISION_COLORS)}
    ppl["_o"] = ppl["구매의사"].map(order)
    ppl = ppl.sort_values(["_o", "리미트"], ascending=[True, False])
    ppl["이름"] = "응답자 " + ppl["응답자"].astype(str)
    xmax = float(ppl[["희망가", "리미트"]].max().max()) * 1.12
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
    fig.update_layout(title="얼마까지 낼 생각인가 · ● 구매희망가 → ■ 가격 리미트",
                      yaxis=dict(autorange="reversed", categoryorder="array", categoryarray=list(ppl["이름"])),
                      xaxis=dict(range=[0, xmax], tickformat=",", ticksuffix="원"))
    fig._rows = len(ppl)  # 앱에서 높이 정할 때 씀
    return fig


def demand_fig(ev: dict) -> go.Figure | None:
    dm = ev["demand"]
    if not dm:
        return None
    fig = go.Figure(go.Scatter(
        x=dm["prices"], y=dm["pct"], line_shape="hv", fill="tozeroy",
        line=dict(color="#257de0", width=3), fillcolor="rgba(37,125,224,0.12)",
        hovertemplate="%{x:,.0f}원이면 %{y:.0f}%<extra></extra>"))
    fig.add_scatter(x=[dm["best_price"]], y=[dm["best_pct"]], mode="markers+text",
                    marker=dict(size=14, color="#257de0"), textposition="middle right",
                    text=[f"  예상 매출 최대: {dm['best_price']:,.0f}원 ({dm['best_pct']:.0f}%)"],
                    hoverinfo="skip")
    fig.update_layout(title="이 가격이면 몇 %가 살 수 있나 (가격 리미트 ≥ 가격)", showlegend=False,
                      xaxis=dict(tickformat=",", ticksuffix="원"), yaxis=dict(range=[0, 105], ticksuffix="%"))
    return fig


# ─────────────────────────── 향미 강도 ───────────────────────────
def intensity_total_fig(res: dict) -> go.Figure | None:
    if "intensity_df" not in res:
        return None
    idf = res["intensity_df"].reindex(A.FLAVOR_ORDER)
    fig = go.Figure()
    for s in idf.columns:
        fig.add_bar(x=idf.index, y=idf[s], name=A.STAGES[s]["label"], marker_color=STAGE_COLORS[s])
    total = idf.sum(axis=1)
    fig.add_scatter(x=idf.index, y=total, mode="text", text=[f"{v:.0f}" for v in total],
                    textposition="top center", showlegend=False, hoverinfo="skip")
    fig.update_layout(barmode="stack", title="향미 강도 합계 (노즈 + 팔레트 + 피니시)",
                      yaxis=dict(range=[0, total.max() * 1.15 if total.max() else 1]))
    return fig


def intensity_stage_figs(res: dict) -> dict[str, go.Figure]:
    if "intensity_df" not in res:
        return {}
    idf = res["intensity_df"].reindex(A.FLAVOR_ORDER)
    out = {}
    for s in idf.columns:
        v = idf[s]
        fig = go.Figure(go.Bar(x=v.index, y=v.values, text=[f"{x:.0f}" for x in v.values],
                               textposition="outside", marker_color=[A.FLAVOR_COLORS[f] for f in v.index]))
        fig.update_layout(title=f"{A.STAGES[s]['label']} 향미 강도", xaxis_tickangle=-60, showlegend=False,
                          yaxis=dict(range=[0, v.max() * 1.2 if v.max() else 1]))
        out[s] = fig
    return out


# ─────────────────────────── 맛 프로필 ───────────────────────────
def taste_figs(res: dict) -> dict[str, go.Figure]:
    out = {}
    for s, r in res["stages"].items():
        t = r["taste"]
        if t is None:
            continue
        labels = A.TASTE_KO[: len(t)]
        fig = go.Figure(go.Scatterpolar(
            r=list(t.values) + [t.values[0]], theta=labels + [labels[0]],
            fill="toself", opacity=0.7, line_color=STAGE_COLORS[s], fillcolor=STAGE_COLORS[s],
            text=[f"{v:.2f}" for v in t.values] + [f"{t.values[0]:.2f}"],
            mode="lines+markers", hovertemplate="%{theta}: %{text}<extra></extra>",
        ))
        fig.update_layout(title=f"{A.STAGES[s]['label']} 맛 프로필 (0~5)", showlegend=False,
                          polar=dict(radialaxis=dict(range=[0, 5], dtick=1, angle=90, tickfont_size=10),
                                     angularaxis=dict(rotation=90, direction="clockwise")))
        out[s] = fig
    return out


# ─────────────────────────── 선호도 ───────────────────────────
def preference_heatmap_fig(res: dict) -> go.Figure | None:
    stages = res["stages"]
    if not stages:
        return None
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
    fig.update_layout(title="향미별 평균 선호 점수 (괄호: 응답 수)", yaxis=dict(autorange="reversed"))
    return fig


def preference_ratio_fig(res: dict) -> go.Figure | None:
    stages = res["stages"]
    if not stages:
        return None
    fig = go.Figure()
    labels = [A.STAGES[s]["label"] for s in stages]
    for key, color in [("긍정(4~5)", "#2E7D32"), ("중립(3)", "#BDBDBD"), ("부정(1~2)", "#C62828")]:
        vals = [stages[s]["ratio"][key] for s in stages]
        fig.add_bar(y=labels, x=vals, name=key, orientation="h", marker_color=color,
                    text=[f"{v:.0f}%" for v in vals], textposition="inside")
    fig.update_layout(barmode="stack", title="긍정 / 중립 / 부정 비율",
                      xaxis=dict(range=[0, 100], ticksuffix="%"), yaxis=dict(autorange="reversed"))
    return fig


# ─────────────────────────── 워드클라우드 ───────────────────────────
def wordcloud_image(words: tuple, font: str, width: int = 700, height: int = 450):
    from wordcloud import WordCloud
    freq = {w: n for w, (n, _) in words}
    color = {w: WORD_COLORS.get(f, "#555555") for w, (_, f) in words}
    scale = width / 700
    wc = WordCloud(font_path=font, width=width, height=height, background_color="white",
                   prefer_horizontal=1.0, min_font_size=int(12 * scale), max_font_size=int(110 * scale),
                   relative_scaling=0.5, margin=int(6 * scale), random_state=1)
    wc.generate_from_frequencies(freq)
    wc.recolor(color_func=lambda word, **_: color.get(word, "#555555"))
    return wc.to_image()


def wordcloud_png(words: dict, font: str, title: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (VIDEO_W, VIDEO_H), "white")
    cloud = wordcloud_image(tuple(sorted(words.items())), font, width=1760, height=880)
    img.paste(cloud, (80, 160))
    ImageDraw.Draw(img).text((80, 60), title, font=ImageFont.truetype(font, 56), fill="#222")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ─────────────────────────── 영상용 내보내기 ───────────────────────────
def all_figures(res: dict) -> list[tuple[str, go.Figure]]:
    """(파일 이름, 그래프) 목록. 번호 순서 = 대본 흐름 순서."""
    figs: list[tuple[str, go.Figure | None]] = []
    if "eval" in res:
        ev = res["eval"]
        figs += [("01_종합점수", scores_fig(ev)), ("03_희망가_리미트", price_dumbbell_fig(ev)),
                 ("04_가격별_구매가능비율", demand_fig(ev))]
    figs.append(("05_향미강도_전체", intensity_total_fig(res)))
    for i, (s, f) in enumerate(intensity_stage_figs(res).items()):
        figs.append((f"06{'abc'[i]}_향미강도_{A.STAGES[s]['label']}", f))
    for i, (s, f) in enumerate(taste_figs(res).items()):
        figs.append((f"07{'abc'[i]}_맛프로필_{A.STAGES[s]['label']}", f))
    figs += [("08_선호도_히트맵", preference_heatmap_fig(res)), ("09_호불호_비율", preference_ratio_fig(res))]
    return [(n, f) for n, f in figs if f is not None]


def video_style(fig: go.Figure, whisky: str = "") -> go.Figure:
    f = go.Figure(fig)
    title = f.layout.title.text or ""
    f.update_layout(
        template="plotly_white", width=VIDEO_W, height=VIDEO_H,
        font=dict(size=26, family="NanumGothic, Malgun Gothic, Noto Sans CJK KR, sans-serif"),
        title=dict(text=f"{title}<br><sup>{whisky}</sup>" if whisky else title, font=dict(size=44), x=0.04, y=0.96),
        margin=dict(l=110, r=80, t=170, b=110),
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0.04, font=dict(size=24), traceorder="normal"),
    )
    f.update_annotations(font_size=26)
    for tr in f.data:
        if tr.type in ("bar", "heatmap", "scatter"):
            tr.update(textfont=dict(size=24))
        if tr.type == "scatter" and tr.marker is not None and tr.mode and "markers" in tr.mode:
            tr.update(marker=dict(size=20))
        if tr.type == "scatterpolar":
            tr.update(marker=dict(size=14), line=dict(width=4))
    if any(tr.type == "scatterpolar" for tr in f.data):
        f.update_layout(polar=dict(angularaxis=dict(tickfont=dict(size=34)),
                                   radialaxis=dict(tickfont=dict(size=20))))
    return f


def _ensure_chrome() -> None:
    """kaleido가 쓸 Chrome이 없으면 한 번 내려받는다 (Streamlit Cloud 대비)."""
    try:
        import kaleido
        kaleido.get_chrome_sync()
    except Exception:
        pass


def figures_to_png(figs: list[tuple[str, go.Figure]], whisky: str) -> tuple[dict[str, bytes], str | None]:
    styled = [video_style(f, whisky) for _, f in figs]
    names = [n for n, _ in figs]
    for attempt in range(2):
        try:
            out = {}
            for n, f in zip(names, styled):
                out[n] = pio.to_image(f, format="png", width=VIDEO_W, height=VIDEO_H)
            return out, None
        except Exception as e:  # Chrome이 없을 때
            err = str(e)
            if attempt == 0:
                _ensure_chrome()
    return {}, err


def report_html(res: dict, whisky: str, images: dict[str, bytes]) -> str:
    """그래프를 확대·저장할 수 있는 HTML 한 장 (인터넷 없이 열림)."""
    parts = [f"<html><head><meta charset='utf-8'><title>{whisky} 테이스팅 리포트</title>"
             "<style>body{font-family:sans-serif;max-width:1200px;margin:24px auto;padding:0 16px}"
             "img{max-width:100%;border:1px solid #eee;margin:8px 0}</style></head><body>"
             f"<h1>🥃 {whisky} 테이스팅 리포트</h1>"
             "<p>그래프 오른쪽 위 카메라 아이콘으로 PNG 저장, 마우스로 확대할 수 있어요.</p>"]
    first = True
    for name, fig in all_figures(res):
        f = go.Figure(fig)
        f.update_layout(height=600)
        parts.append(f"<h3>{name}</h3>" + f.to_html(full_html=False, include_plotlyjs=first,
                                                     config={"toImageButtonOptions": {"format": "png", "scale": 3,
                                                                                      "filename": name}}))
        first = False
    for name, b in images.items():
        parts.append(f"<h3>{name}</h3><img src='data:image/png;base64,{base64.b64encode(b).decode()}'>")
    parts.append("</body></html>")
    return "".join(parts)


def build_visual_zip(res: dict, whisky: str) -> tuple[bytes, list[str]]:
    """영상용 PNG(1920×1080) + HTML 리포트를 ZIP 하나로. (ZIP, 안내 메시지들)"""
    notes = []
    images: dict[str, bytes] = {}
    font = korean_font()
    if "eval" in res and font:
        png = pictogram_png(res["eval"]["decision_dist"])
        if png:
            images["02_구매의사"] = png
    if font:
        for i, (s, r) in enumerate((s, r) for s, r in res["stages"].items() if r["words"]):
            images[f"10{'abc'[i]}_워드클라우드_{A.STAGES[s]['label']}"] = wordcloud_png(
                r["words"], font, f"{A.STAGES[s]['label']} 코멘트")
    else:
        notes.append("한글 폰트가 없어 사람 아이콘·워드클라우드 이미지는 빠졌어요.")
    pngs, err = figures_to_png(all_figures(res), whisky)
    if err:
        notes.append("그래프 PNG 변환에 실패해서 HTML 리포트만 넣었어요. HTML에서 그래프마다 카메라 아이콘으로 PNG를 받을 수 있어요.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, b in sorted({**pngs, **images}.items()):
            z.writestr(f"{name}.png", b)
        z.writestr("00_리포트_전체.html", report_html(res, whisky, images))
    return buf.getvalue(), notes
