"""대본 검수 — 분석 결과와 대본을 대조해 첨삭 대본(.docx)과 촬영용 대본(.docx)을 만든다."""
from __future__ import annotations

import copy
import datetime as dt
import io
import json
import re
import zipfile

from lxml import etree

import llm

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
NS = {"w": W_NS}
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
AUTHOR = "AI 검수"
BLUE = "0070C0"

TYPES = ["틀림", "과장", "반올림", "확인 필요", "확인 불가"]

# ─────────────────────────── AI 지시문 ───────────────────────────
REVIEW_SYSTEM = """너는 위스키 블라인드 테이스팅 영상 대본의 팩트체커다.
설문 분석 결과(JSON)와 대본을 대조해서, 대본에서 데이터와 어긋나는 부분을 찾아 고친다.

[원칙]
1. 근거는 오직 제공된 분석 결과 JSON이다. 공식 테이스팅 노트·도수·가격·증류소 정보 같은 외부 정보는 검수하지 않는다.
   단, 대본 안에서 스스로 모순되는 것(예: 제목의 위스키 이름이 본문과 다름)은 지적한다.
2. 검수 대상: 숫자·순위, 인원과 빈도 표현("많은 사람들", "주로", "지속적으로", "대부분"), 응답자 의견 인용,
   데이터를 근거로 한 해석과 결론.
3. 진행자의 감상·비유·추천 문구처럼 데이터로 맞다 틀리다 할 수 없는 주관적 표현은 건드리지 않는다.
4. 계산 기준은 meta.rules를 따른다. 대본 숫자가 이 기준으로 맞으면 맞는 것이다.
5. 숫자는 JSON에 있는 값을 그대로 쓴다. 새로 계산하지 말고, 필요하면 JSON 값끼리의 단순 차이만 쓴다.
   반올림은 소수 셋째 자리에서 한다.
6. 의견 인용은 respondents와 comments_by_flavor에서 실제로 누가 무엇을 썼는지 확인한다.
   "많은 사람들"이라고 썼는데 1~2명이면 과장이다.

[판정 유형]
- 틀림: 데이터와 반대되거나 숫자가 다르다.
- 과장: 소수 의견을 다수처럼 쓰거나 근거보다 센 표현. 고칠 때 인원수를 넣어 구체적으로 쓴다.
- 반올림: 반올림 자리만 틀렸다.
- 확인 필요: 데이터로 판단할 수 없지만 착오·오타로 보인다. 고치지 말고 메모만 단다.
- 확인 불가: 데이터에 없는 인용이나 주장이다. 데이터에 있는 표현으로 바꾸는 안을 준다.

[수정 작성법]
- p: 문단 번호 ([P번호]).
- old: 그 문단에서 그대로 복사한 연속된 글자. 고칠 부분만 최소한으로 (문장 전체가 아니라 바뀌는 구절).
- new: old 자리에 들어갈 글. 대본 문체를 그대로 유지한다. 메모만 달 때는 null.
- reason: 근거를 짧게 (숫자, 몇 명, 응답자 번호). 해요체.
- 같은 문단에 고칠 곳이 여러 개면 수정을 여러 개로 나눈다.

[추가 인사이트]
대본에 아직 없거나 약하게만 다룬, 영상에 쓸 만한 데이터 발견 5~7개를 쓴다.
title은 짧은 한 줄, body는 2~4문장이며 대본 문체("~다")로 쓰고 숫자를 넣는다. 숫자는 JSON 값만 쓴다.
후보: 블라인드 추정(캐스크·숙성 연수)과 실제의 차이, 대본에 실제 가격이 있으면 체감 가격과의 차이,
점수와 구매의사의 관계, 호불호가 가장 갈린 향미, 가장 사랑받은/미움받은 노트, 대본 해석과 다른 데이터.
대본 주장과 다른 해석이면 그 점을 밝힌다. 응답 수가 적은 값에는 응답 수를 함께 적는다.

[출력]
설명 없이 JSON 하나만 출력한다:
{"edits":[{"p":0,"old":"...","new":"...","type":"틀림","reason":"..."}],
 "insights":[{"title":"...","body":"..."}]}"""

FINAL_SYSTEM = """너는 위스키 블라인드 테이스팅 영상의 대본 작가다.
원본 대본, 팩트체크 수정 목록, 추가 인사이트를 받아 영상 촬영에 바로 쓸 최종 대본을 쓴다.

[규칙]
1. 원본의 구성(섹션 순서, 제목, 항목)과 말투를 유지한다. 새로 쓰는 게 아니라 다듬는 것이다.
2. 수정 목록의 new를 반영한다. new가 없는 항목(확인 필요)은 그 표현을 단정하지 않게 다듬거나 그대로 둔다.
3. 추가 인사이트는 관련 섹션에 자연스럽게 녹인다. 맞는 자리가 없으면 마지막에
   "## 블라인드 데이터로 본 포인트" 섹션을 만들어 넣는다.
4. 숫자는 원본, 수정 목록, 인사이트, 분석 결과 JSON에 있는 값만 쓴다. 새 숫자를 만들지 않는다.
5. 응답자 번호(예: 9·10번)는 영상에 맞지 않으니 "두 분", "한 분"처럼 바꾼다.
6. 오탈자를 바로잡고, 내용 없는 빈 글머리는 지운다.
7. 형식은 마크다운: "# " 대본 제목, "## " 섹션, "### " 소제목, "- " 글머리, "1. " 번호 목록, **굵게**.
8. 대본 외의 설명이나 인사말 없이 대본만 출력한다."""


# ─────────────────────────── docx 읽기 ───────────────────────────
class Docx:
    def __init__(self, data: bytes):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.files = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
        self.doc = etree.fromstring(self.files["word/document.xml"])
        self.body = self.doc.find("w:body", NS)
        self._merge_runs()
        self.comments: list[tuple[int, str]] = []
        self._next_comment = self._max_comment_id() + 1
        self._rev = 90000

    # 글자가 여러 run에 쪼개져 있으면 찾을 수 없으니, 서식이 같은 이웃 run을 합친다
    def _merge_runs(self):
        for p in self.body.iter(W + "p"):
            for e in list(p):
                if e.tag in (W + "proofErr",):
                    p.remove(e)
            prev = None
            for r in list(p):
                if r.tag != W + "r" or not _plain_run(r):
                    prev = None
                    continue
                for br in r.findall("w:lastRenderedPageBreak", NS):
                    r.remove(br)
                if prev is not None and _rpr_key(prev) == _rpr_key(r):
                    pt, rt = prev.find("w:t", NS), r.find("w:t", NS)
                    pt.text = (pt.text or "") + (rt.text or "")
                    pt.set(XML_SPACE, "preserve")
                    p.remove(r)
                else:
                    prev = r

    def paragraphs(self) -> list:
        return [p for p in self.body.iter(W + "p")]

    def texts(self) -> list[str]:
        return ["".join(t.text or "" for t in p.iter(W + "t")) for p in self.paragraphs()]

    def numbered_text(self) -> str:
        return "\n".join(f"[P{i}] {t}" for i, t in enumerate(self.texts()) if t.strip())

    # ── 수정 넣기
    def _max_comment_id(self) -> int:
        if "word/comments.xml" not in self.files:
            return -1
        c = etree.fromstring(self.files["word/comments.xml"])
        ids = [int(e.get(W + "id")) for e in c.findall("w:comment", NS)]
        return max(ids, default=-1)

    def _new_comment(self, text: str) -> int:
        cid = self._next_comment
        self._next_comment += 1
        self.comments.append((cid, text))
        return cid

    def _rev_attrs(self) -> dict:
        self._rev += 1
        return {W + "id": str(self._rev), W + "author": AUTHOR,
                W + "date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}

    def redline(self, p_idx: int, old: str, new: str | None, note: str | None) -> str:
        """결과: '적용' / '메모만' / '문단 메모' / '못 찾음'."""
        paras = self.paragraphs()
        texts = self.texts()
        order = ([p_idx] if 0 <= p_idx < len(paras) else []) + [i for i in range(len(paras)) if i != p_idx]
        for i in order:
            if old and old in texts[i]:
                for r in paras[i].iter(W + "r"):
                    t = r.find("w:t", NS)
                    if t is not None and _plain_run(r) and old in (t.text or "") and r.getparent().tag == W + "p":
                        self._split_run(r, old, new, note)
                        return "적용" if new is not None else "메모만"
                # 여러 run에 걸쳐 있으면 문단 전체에 메모로 제안
                self._paragraph_comment(paras[i], _suggestion(note, old, new))
                return "문단 메모"
        if 0 <= p_idx < len(paras):
            self._paragraph_comment(paras[p_idx], _suggestion(note, old, new))
            return "문단 메모"
        return "못 찾음"

    def _split_run(self, r, old, new, note):
        t = r.find("w:t", NS)
        before, after = (t.text or "").split(old, 1)
        rpr = r.find("w:rPr", NS)
        parent, idx = r.getparent(), r.getparent().index(r)
        parent.remove(r)
        nodes = []
        if before:
            nodes.append(_run(rpr, before))
        cid = self._new_comment(note) if note else None
        if cid is not None:
            nodes.append(_el("commentRangeStart", {W + "id": str(cid)}))
        if new is None:
            nodes.append(_run(rpr, old))
        elif new.startswith(old):
            nodes.append(_run(rpr, old))
            ins = _el("ins", self._rev_attrs())
            ins.append(_run(rpr, new[len(old):]))
            nodes.append(ins)
        else:
            d = _el("del", self._rev_attrs())
            d.append(_run(rpr, old, deleted=True))
            nodes.append(d)
            if new:
                ins = _el("ins", self._rev_attrs())
                ins.append(_run(rpr, new))
                nodes.append(ins)
        if cid is not None:
            nodes += _comment_end(cid)
        if after:
            nodes.append(_run(rpr, after))
        for k, n in enumerate(nodes):
            parent.insert(idx + k, n)

    def _paragraph_comment(self, p, text):
        cid = self._new_comment(text)
        ppr = p.find("w:pPr", NS)
        p.insert(0 if ppr is None else p.index(ppr) + 1, _el("commentRangeStart", {W + "id": str(cid)}))
        for n in _comment_end(cid):
            p.append(n)

    def add_insights(self, insights: list[dict], title="추가적인 인사이트 (AI 데이터 분석)",
                     note="※ 설문 원자료를 AI가 다시 살펴보고 대본에 쓸 만한 포인트를 정리했다. "
                          "응답자가 적어 한두 명 차이로 숫자가 달라질 수 있다."):
        sect = self.body.find("w:sectPr", NS)
        at = self.body.index(sect) if sect is not None else len(self.body)
        paras = [_el("p"), _para([(title, dict(bold=True, size=28))], spacing=(240, 120), keep_next=True),
                 _para([(note, dict(italic=True, size=18))], spacing=(0, 120))]
        for it in insights:
            paras.append(_para([("– ", {}), ((it.get("title") or "").strip() + " ", dict(bold=True)),
                                ((it.get("body") or "").strip(), {})], spacing=(0, 80), indent=True))
        for k, p in enumerate(paras):
            self.body.insert(at + k, p)

    def save(self) -> bytes:
        files = dict(self.files)
        files["word/document.xml"] = etree.tostring(self.doc, xml_declaration=True, encoding="UTF-8", standalone=True)
        if self.comments:
            _write_comments(files, self.comments)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, b in files.items():
                z.writestr(n, b)
        return buf.getvalue()


def _el(tag, attrs=None):
    e = etree.Element(W + tag, nsmap={"w": W_NS})
    for k, v in (attrs or {}).items():
        e.set(k, v)
    return e


def _plain_run(r) -> bool:
    kids = [c.tag for c in r]
    allowed = {W + "rPr", W + "t", W + "lastRenderedPageBreak"}
    return set(kids) <= allowed and kids.count(W + "t") == 1


def _rpr_key(r) -> bytes:
    rpr = r.find("w:rPr", NS)
    return b"" if rpr is None else etree.tostring(rpr)


def _run(rpr, text, deleted=False):
    r = _el("r")
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    t = _el("delText" if deleted else "t")
    t.text = text
    t.set(XML_SPACE, "preserve")
    r.append(t)
    return r


def _comment_end(cid):
    end = _el("commentRangeEnd", {W + "id": str(cid)})
    ref_run = _el("r")
    ref_run.append(_el("commentReference", {W + "id": str(cid)}))
    return [end, ref_run]


def _para(parts, spacing=(0, 0), keep_next=False, indent=False):
    p = _el("p")
    ppr = _el("pPr")
    if keep_next:
        ppr.append(_el("keepNext"))
    ppr.append(_el("spacing", {W + "before": str(spacing[0]), W + "after": str(spacing[1])}))
    if indent:
        ppr.append(_el("ind", {W + "left": "360", W + "hanging": "240"}))
    p.append(ppr)
    for text, fmt in parts:
        r = _el("r")
        rpr = _el("rPr")
        if fmt.get("bold"):
            rpr.append(_el("b"))
            rpr.append(_el("bCs"))
        if fmt.get("italic"):
            rpr.append(_el("i"))
            rpr.append(_el("iCs"))
        rpr.append(_el("color", {W + "val": BLUE}))
        if fmt.get("size"):
            rpr.append(_el("sz", {W + "val": str(fmt["size"])}))
            rpr.append(_el("szCs", {W + "val": str(fmt["size"])}))
        r.append(rpr)
        t = _el("t")
        t.text = text
        t.set(XML_SPACE, "preserve")
        r.append(t)
        p.append(r)
    return p


def _suggestion(note, old, new):
    s = note or ""
    if new is not None and old:
        s += f"\n제안: '{old}' → '{new}'"
    return s.strip()


def _write_comments(files: dict, comments: list[tuple[int, str]]):
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = "word/comments.xml"
    if path in files:
        root = etree.fromstring(files[path])
    else:
        root = etree.Element(W + "comments", nsmap={"w": W_NS})
    for cid, text in comments:
        c = _el("comment", {W + "id": str(cid), W + "author": AUTHOR, W + "date": now, W + "initials": "AI"})
        for line in text.split("\n"):
            p = _el("p")
            r = _el("r")
            t = _el("t")
            t.text = line
            t.set(XML_SPACE, "preserve")
            r.append(t)
            p.append(r)
            c.append(p)
        root.append(c)
    files[path] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    rels_path = "word/_rels/document.xml.rels"
    rels = etree.fromstring(files[rels_path])
    ctype = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
    if not any(r.get("Type") == ctype for r in rels):
        ids = [int(re.sub(r"\D", "", r.get("Id")) or 0) for r in rels]
        rel = etree.SubElement(rels, "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship")
        rel.set("Id", f"rId{max(ids, default=0) + 1}")
        rel.set("Type", ctype)
        rel.set("Target", "comments.xml")
        files[rels_path] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)

    ct = etree.fromstring(files["[Content_Types].xml"])
    if not any(o.get("PartName") == "/word/comments.xml" for o in ct):
        o = etree.SubElement(ct, "{http://schemas.openxmlformats.org/package/2006/content-types}Override")
        o.set("PartName", "/word/comments.xml")
        o.set("ContentType", "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml")
        files["[Content_Types].xml"] = etree.tostring(ct, xml_declaration=True, encoding="UTF-8", standalone=True)


# ─────────────────────────── AI 검수 ───────────────────────────
def review_request(facts_json: str, script_text: str, whisky: str) -> str:
    return (f"# 위스키: {whisky or '(이름 없음)'}\n\n## 분석 결과 JSON\n{facts_json}\n\n"
            f"## 대본 (문단 번호)\n{script_text}\n\n위 원칙대로 수정 목록과 추가 인사이트를 JSON으로 출력해.")


def run_review(secrets, facts_json: str, docx_bytes: bytes, whisky: str) -> dict:
    d = Docx(docx_bytes)
    raw = llm.call(secrets, REVIEW_SYSTEM, review_request(facts_json, d.numbered_text(), whisky), json_mode=True)
    out = llm.parse_json(raw)
    out.setdefault("edits", [])
    out.setdefault("insights", [])
    return out


def build_reviewed_docx(docx_bytes: bytes, review: dict) -> tuple[bytes, list[dict]]:
    """수정 목록을 원본 Word에 변경 추적 + 메모로 넣고, 맨 아래에 파란 인사이트를 붙인다."""
    d = Docx(docx_bytes)
    log = []
    for e in review.get("edits", []):
        old = (e.get("old") or "").strip("\n")
        new = e.get("new")
        typ = e.get("type") or "확인 필요"
        note = f"[{typ}] {e.get('reason') or ''}".strip()
        try:
            p = int(e.get("p", -1))
        except (TypeError, ValueError):
            p = -1
        status = d.redline(p, old, new if typ != "확인 필요" else None, note) if old else "못 찾음"
        log.append({"판정": typ, "원문": old, "수정": new, "이유": e.get("reason"), "반영": status})
    if review.get("insights"):
        d.add_insights(review["insights"])
    return d.save(), log


# ─────────────────────────── 촬영용 대본 ───────────────────────────
def final_request(script_text: str, review: dict, facts_json: str, style: str = "") -> str:
    edits = [{k: e.get(k) for k in ("p", "old", "new", "type", "reason")} for e in review.get("edits", [])]
    req = (f"## 원본 대본 (문단 번호)\n{script_text}\n\n"
           f"## 팩트체크 수정 목록\n{json.dumps(edits, ensure_ascii=False, indent=1)}\n\n"
           f"## 추가 인사이트\n{json.dumps(review.get('insights', []), ensure_ascii=False, indent=1)}\n\n"
           f"## 분석 결과 JSON (숫자 확인용)\n{facts_json}\n\n")
    if style.strip():
        req += f"## 대본 스타일 요청\n{style.strip()}\n\n"
    return req + "위 규칙대로 촬영용 최종 대본을 마크다운으로 출력해."


def run_final(secrets, docx_bytes: bytes, review: dict, facts_json: str, style: str = "") -> str:
    d = Docx(docx_bytes)
    md = llm.call(secrets, FINAL_SYSTEM, final_request(d.numbered_text(), review, facts_json, style))
    return re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", md.strip())


def markdown_to_docx(md: str, title: str = "") -> bytes:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document()
    for name in ["Normal", "Heading 1", "Heading 2", "Heading 3", "Title", "List Bullet", "List Number"]:
        st = doc.styles[name]
        st.font.name = "맑은 고딕"
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "맑은 고딕")
    doc.styles["Normal"].font.size = Pt(11)
    zoom = doc.settings.element.find(qn("w:zoom"))
    if zoom is not None and zoom.get(qn("w:percent")) is None:   # 기본 템플릿에 빠진 값 (엄격한 검사기 대비)
        zoom.set(qn("w:percent"), "100")
    if title:
        doc.core_properties.title = title

    def add_inline(par, text):
        for k, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
            if part:
                par.add_run(part).bold = bool(k % 2)

    for line in md.splitlines():
        s = line.rstrip()
        if not s.strip():
            continue
        if s.startswith("# "):
            doc.add_heading(s[2:].strip(), level=0)
        elif s.startswith("## "):
            doc.add_heading(s[3:].strip(), level=1)
        elif s.startswith("### "):
            doc.add_heading(s[4:].strip(), level=2)
        elif re.match(r"^\s*[-*] ", s):
            add_inline(doc.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*] ", "", s))
        elif re.match(r"^\s*\d+[.)] ", s):
            add_inline(doc.add_paragraph(style="List Number"), re.sub(r"^\s*\d+[.)] ", "", s))
        else:
            add_inline(doc.add_paragraph(), s)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
