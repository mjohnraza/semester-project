"""
Build the project PowerPoint deck with python-pptx.
Professional, 16:9, editable slides: title, problem, USP, architecture,
the six Webz areas, tech stack, metrics/comparison, next steps.
"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

NAVY   = RGBColor(0x0B, 0x1F, 0x3A)
BLUE   = RGBColor(0x1E, 0x4D, 0x8C)
LBLUE  = RGBColor(0x3E, 0x7C, 0xBF)
TEAL   = RGBColor(0x0E, 0x9F, 0x8C)
GOLD   = RGBColor(0xE8, 0xA9, 0x2C)
INK    = RGBColor(0x33, 0x33, 0x33)
GREY   = RGBColor(0x66, 0x66, 0x66)
WHITE  = RGBColor(0xFF, 0xFF, 0xFF)
PALE   = RGBColor(0xEE, 0xF2, 0xF7)
CARD   = RGBColor(0xF7, 0xF9, 0xFC)

prs = Presentation()
prs.slide_width  = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]

def slide():
    return prs.slides.add_slide(BLANK)

def rect(s, x, y, w, h, fill=None, line=None, shape=MSO_SHAPE.RECTANGLE):
    sp = s.shapes.add_shape(shape, x, y, w, h)
    sp.shadow.inherit = False
    if fill is None:
        sp.fill.background()
    else:
        sp.fill.solid(); sp.fill.fore_color.rgb = fill
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line; sp.line.width = Pt(1)
    return sp

def txt(s, x, y, w, h, lines, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    tb = s.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = Pt(2); tf.margin_right = Pt(2)
    tf.margin_top = Pt(1); tf.margin_bottom = Pt(1)
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        if ln.get("space_after") is not None:
            p.space_after = Pt(ln["space_after"])
        if ln.get("space_before") is not None:
            p.space_before = Pt(ln["space_before"])
        if ln.get("line_spacing") is not None:
            p.line_spacing = ln["line_spacing"]
        for run_src in ln["runs"]:
            r = p.add_run()
            r.text = run_src["text"]
            f = r.font
            f.size = Pt(run_src.get("size", 14))
            f.bold = run_src.get("bold", False)
            f.italic = run_src.get("italic", False)
            f.color.rgb = run_src.get("color", INK)
            f.name = run_src.get("font", "Calibri")
    return tb

def bullet_box(s, x, y, w, h, items, size=14, gap=6, color=INK, bullet_color=BLUE):
    tb = s.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Pt(2); tf.margin_right = Pt(2)
    for i, item in enumerate(items):
        if isinstance(item, tuple):
            text = item[0]
            lvl = item[1] if len(item) > 1 else 0
            bold = item[2] if len(item) > 2 else False
            col = item[3] if len(item) > 3 else color
            sz = item[4] if len(item) > 4 else (size if lvl == 0 else size - 1)
        else:
            text, lvl, bold, col, sz = item, 0, False, color, size
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.level = lvl
        p.space_after = Pt(gap)
        p.line_spacing = 1.0
        if lvl == 0:
            r0 = p.add_run(); r0.text = "▸ "
            r0.font.color.rgb = bullet_color; r0.font.size = Pt(sz); r0.font.bold = True
        r = p.add_run(); r.text = text
        r.font.size = Pt(sz if lvl == 0 else size - 1)
        r.font.bold = bold
        r.font.color.rgb = col
        r.font.name = "Calibri"
    return tb

def header(s, title, subtitle=None, num=None):
    rect(s, 0, 0, prs.slide_width, Inches(1.05), fill=NAVY)
    rect(s, 0, Inches(1.05), prs.slide_width, Pt(3), fill=GOLD)
    txt(s, Inches(0.55), Inches(0.14), prs.slide_width - Inches(1.1), Inches(0.5),
        [{"runs":[{"text":title,"size":26,"bold":True,"color":WHITE}],"space_after":0}])
    if subtitle:
        txt(s, Inches(0.57), Inches(0.58), prs.slide_width - Inches(1.1), Inches(0.4),
            [{"runs":[{"text":subtitle,"size":12,"color":RGBColor(0xCF,0xDB,0xEC)}],"space_after":0}])
    if num is not None:
        txt(s, prs.slide_width - Inches(0.7), Inches(0.14), Inches(0.5), Inches(0.5),
            [{"runs":[{"text":str(num),"size":18,"bold":True,"color":GOLD}],"align":PP_ALIGN.RIGHT,"space_after":0}])

def footer(s, idx, total):
    txt(s, Inches(0.5), prs.slide_height - Inches(0.42), prs.slide_width - Inches(1.0), Inches(0.35),
        [{"runs":[{"text":"Agentic Digital Product Recommender  ·  Webz cohort","size":9,"color":GREY}],"space_after":0}])
    txt(s, prs.slide_width - Inches(1.2), prs.slide_height - Inches(0.42), Inches(0.7), Inches(0.35),
        [{"runs":[{"text":f"{idx} / {total}","size":9,"color":GREY}],"align":PP_ALIGN.RIGHT,"space_after":0}])

def card(s, x, y, w, h, title, body_lines, tcolor=NAVY, fill=CARD, tsize=15, bsize=12):
    rect(s, x, y, w, h, fill=fill, line=RGBColor(0xDD,0xE3,0xEC))
    rect(s, x, y, w, Pt(4), fill=tcolor)
    txt(s, x + Inches(0.18), y + Inches(0.12), w - Inches(0.36), Inches(0.4),
        [{"runs":[{"text":title,"size":tsize,"bold":True,"color":tcolor}],"space_after":0}])
    txt(s, x + Inches(0.18), y + Inches(0.52), w - Inches(0.36), h - Inches(0.62),
        body_lines)

def table(s, x, y, w, h, data, col_widths=None, header_fill=BLUE, fs=11):
    rows = len(data); cols = len(data[0])
    gtbl = s.shapes.add_table(rows, cols, x, y, w, h)
    tbl = gtbl.table
    if col_widths:
        for i, cw in enumerate(col_widths):
            tbl.columns[i].width = cw
    for ri, row in enumerate(data):
        for ci, val in enumerate(row):
            cell = tbl.cell(ri, ci)
            cell.margin_left = Pt(6); cell.margin_right = Pt(6)
            cell.margin_top = Pt(3); cell.margin_bottom = Pt(3)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame; tf.word_wrap = True
            p = tf.paragraphs[0]; p.text = str(val)
            for r in p.runs:
                r.font.name = "Calibri"
                r.font.size = Pt(fs if ri else fs + 1)
                if ri == 0:
                    r.font.bold = True
                    r.font.color.rgb = WHITE
                else:
                    r.font.color.rgb = INK
            if ri == 0:
                cell.fill.solid(); cell.fill.fore_color.rgb = header_fill
            elif ri % 2 == 0:
                cell.fill.solid(); cell.fill.fore_color.rgb = PALE
            else:
                cell.fill.solid(); cell.fill.fore_color.rgb = WHITE
    return tbl

# ================================ SLIDE 1 — TITLE
s = slide()
rect(s, 0, 0, prs.slide_width, prs.slide_height, fill=NAVY)
rect(s, 0, Inches(2.45), prs.slide_width, Inches(2.75), fill=BLUE)
rect(s, 0, Inches(2.40), prs.slide_width, Pt(4), fill=GOLD)
for i, (sx, sw, sc) in enumerate([(0.0, 0.18, TEAL), (0.18, 0.18, LBLUE), (0.36, 0.18, BLUE)]):
    rect(s, Inches(0.0) + sx, Inches(2.45), sw*Inches(16), Inches(0.12), fill=sc)
txt(s, Inches(0.9), Inches(0.7), prs.slide_width - Inches(1.8), Inches(1.6),
    [{"runs":[{"text":"Agentic Digital","size":52,"bold":True,"color":WHITE},
              {"text":"Product Recommender","size":52,"bold":True,"color":GOLD}],"space_after":6}])
txt(s, Inches(0.9), Inches(2.15), prs.slide_width - Inches(1.8), Inches(0.7),
    [{"runs":[{"text":"Webz cohort","size":30,"italic":True,"color":RGBColor(0xBF,0xCE,0xE0)}],"space_after":0}])
txt(s, Inches(0.95), Inches(2.75), prs.slide_width - Inches(1.8), Inches(1.9),
    [{"runs":[{"text":"A recommendation engine you can audit — with live review evidence from Amazon, e-commerce, community and review-blog sources.","size":17,"color":RGBColor(0xD6,0xE0,0xEC)}],"space_after":10},
     {"runs":[{"text":"Tech stack","size":17,"bold":True,"color":GOLD}],"space_after":0}])
chips = [("FastAPI · LangGraph · PydanticAI", "backend AI stack"),
         ("BM25 + Dense · RRF + MMR", "multimodal retrieval"),
         ("OpenTelemetry · Auth0 · SQLite/JSON", "observability + data")]
cx = 0.95; cw = 2.95
for chip, sub in chips:
    rect(s, Inches(cx), Inches(4.9), Inches(cw), Inches(1.35), fill=RGBColor(0x16,0x2C,0x4A), line=RGBColor(0x2A,0x4A,0x7A))
    txt(s, Inches(cx+0.15), Inches(5.05), Inches(cw-0.3), Inches(0.5),
        [{"runs":[{"text":chip,"size":18,"bold":True,"color":GOLD}],"space_after":0}])
    txt(s, Inches(cx+0.15), Inches(5.55), Inches(cw-0.3), Inches(0.6),
        [{"runs":[{"text":sub,"size":11,"color":RGBColor(0xAF,0xC4,0xDE)}],"space_after":0}])
    cx += cw + 0.25
txt(s, Inches(0.95), Inches(6.95), prs.slide_width - Inches(1.8), Inches(0.4),
    [{"runs":[{"text":"Muhammad John Raza (23k0069) · Urooj Baloch (23k0071) · Zoha Ahmed (23k23i2555)","size":12,"color":RGBColor(0x9F,0xB2,0xCE)}],"space_after":0}])

# ================================ SLIDE 2 — AGENDA
s = slide()
header(s, "Agenda", "What this deck covers", num=2)
items = [
    ("01", "Problem & opportunity", "Why cross-market review intelligence is a hard problem — and what a single Webz catalog unlocks."),
    ("02", "Unique Selling Proposition", "Auditability, multimodal fusion, and a demand proxy that outranks stale review volume."),
    ("03", "Architecture", "FastAPI + LangGraph + PydanticAI + React; the Webz extension to the recommendation pipeline."),
    ("04", "Six follow-on areas", "Browser-extension reading log, retrieval enrichment, EvidenceAdvisor, WebzScore scoring, dual radar, WebzAnalytics."),
    ("05", "Tech stack", "Full dependency map from FastAPI to the React frontend."),
    ("06", "Metrics & comparison", "41 recent reviews outranking 9 stale ones; per-market volume; freshness deltas."),
    ("07", "Next steps", "From prototype demonstration to production observability."),
]
iy = 1.45
for num, t, d in items:
    rect(s, Inches(0.55), Inches(iy), Inches(0.62), Inches(0.62), fill=NAVY, shape=MSO_SHAPE.OVAL)
    txt(s, Inches(0.55), Inches(iy+0.12), Inches(0.62), Inches(0.4),
        [{"runs":[{"text":num,"size":17,"bold":True,"color":GOLD}],"align":PP_ALIGN.CENTER,"space_after":0}])
    txt(s, Inches(1.4), Inches(iy - 0.06), prs.slide_width - Inches(1.9), Inches(0.72),
        [{"runs":[{"text":t,"size":16,"bold":True,"color":NAVY}],"space_after":1},
         {"runs":[{"text":d,"size":11,"color":GREY}],"space_after":0}])
    iy += 0.78
footer(s, 2, 7)

# ================================ SLIDE 3 — THE PROBLEM
s = slide()
header(s, "The problem: product decisions outrun the evidence", subtitle="Why 3 hours of affiliate reading is the wrong way to shortlist a technical product", num=3)
card(s, Inches(0.55), Inches(1.4), Inches(5.9), Inches(2.6), "G2 / Capterra / affiliate listicles",
    [{"runs":[{"text":"Rankings are shaped by vendor placement and review volume — not by your budget, must-have features, or stack.","size":12.5,"color":INK}],"space_after":4},
     {"runs":[{"text":"Prices are stale; features are vague; nothing is traceable to a single page read.","size":12.5,"color":INK}],"space_after":0}])
card(s, Inches(0.55), Inches(4.2), Inches(5.9), Inches(2.7), "LLM chat answers",
    [{"runs":[{"text":"A chat response cannot tell you which price it read, or when it was crawled.","size":12.5,"color":INK}], "space_after":4},
     {"runs":[{"text":"Unverified claims are presented as facts — no source URL, no confidence, no retry on new evidence.","size":12.5,"color":INK}], "space_after":0}])
rect(s, Inches(6.75), Inches(1.4), Inches(6.05), Inches(5.5), fill=PALE)
rect(s, Inches(6.75), Inches(1.4), Inches(6.05), Pt(4), fill=GOLD)
txt(s, Inches(6.95), Inches(1.55), Inches(5.7), Inches(0.5),
    [{"runs":[{"text":"Targeted problem","size":18,"bold":True,"color":NAVY}],"space_after":0}])
txt(s, Inches(6.95), Inches(2.1), Inches(5.65), Inches(4.6),
    [{"runs":[{"text":"A recommendation engine that (1) crawls real review-blog, e-commerce, and community sources, (2) fuses reviews with the product catalog via BM25 + dense + RRF, (3) verifies every claim against retrieved reviews with a PydanticAI advisor, and (4) reports an audit-trail of source, confidence, and trace ID — for students, indie developers, and small teams.","size":13.5,"color":INK}],"space_after":8},
     {"runs":[{"text":"What happens today","size":13,"bold":True,"color":BLUE}],"space_after":3},
     {"runs":[{"text":"·  Vendor placement and review volume distort rankings.","size":12,"color":INK}],"space_after":2},
     {"runs":[{"text":"·  Single-source dependence: one review-blog or forum thread drives a purchase.","size":12,"color":INK}],"space_after":2},
     {"runs":[{"text":"·  No audit trail: no source, no date, no confidence, no retry on new evidence.","size":12,"color":INK}],"space_after":2},
     {"runs":[{"text":"·  ~3 hours spent across stale affiliate pages vs. ~10 minutes for a defensible shortlist.","size":12,"color":INK}],"space_after":0}])
footer(s, 3, 7)

# ================================ SLIDE 4 — USP
s = slide()
header(s, "Unique Selling Proposition", subtitle="Clarity of USP: an auditable, multimodal, demand-aware recommendation engine", num=4)
rect(s, Inches(0.55), Inches(1.4), Inches(6.05), Inches(5.5), fill=NAVY)
rect(s, Inches(0.55), Inches(1.4), Inches(6.05), Pt(4), fill=GOLD)
txt(s, Inches(0.75), Inches(1.55), Inches(5.6), Inches(0.5),
    [{"runs":[{"text":"Our USP","size":18,"bold":True,"color":GOLD}],"space_after":0}])
txt(s, Inches(0.75), Inches(2.05), Inches(5.7), Inches(4.8),
    [{"runs":[{"text":"We replace the opaque chatbot answer with a cited, verified shortlist.","size":14,"bold":True,"color":WHITE}],"space_after":10},
     {"runs":[{"text":"ONE","size":14,"bold":True,"color":GOLD}],"space_after":3},
     {"runs":[{"text":"Audit trail: source_url, evidence_links, verification method, confidence, trace ID — every recommendation is reproducible.","size":12.5,"color":RGBColor(0xD6,0xE0,0xEC)}],"space_after":10},
     {"runs":[{"text":"TWO","size":14,"bold":True,"color":GOLD}],"space_after":3},
     {"runs":[{"text":"Multimodal fusion: BM25 + dense + RRF merges catalog records with live review text, section and category boosts.","size":12.5,"color":RGBColor(0xD6,0xE0,0xEC)}],"space_after":10},
     {"runs":[{"text":"THREE","size":14,"bold":True,"color":GOLD}],"space_after":3},
     {"runs":[{"text":"Demand proxy: WebzScore weights review volume, reviewer count, inverted domain influence, recency, and language density — so 41 recent reviews outrank 9 stale ones.","size":12.5,"color":RGBColor(0xD6,0xE0,0xEC)}],"space_after":0}])
rect(s, Inches(6.75), Inches(1.4), Inches(6.05), Inches(5.5), fill=CARD, line=RGBColor(0xDD,0xE3,0xEC))
rect(s, Inches(6.75), Inches(1.4), Inches(6.05), Pt(4), fill=TEAL)
txt(s, Inches(6.95), Inches(1.55), Inches(5.7), Inches(0.5),
    [{"runs":[{"text":"Why it matters","size":18,"bold":True,"color":TEAL}],"space_after":0}])
bullet_box(s, Inches(6.95), Inches(2.15), Inches(5.65), Inches(4.6), [
    "Students and indie developers make tool/SaaS picks in ~10 minutes — not ~3 hours.",
    "Sparse evidence is labelled, not fabricated: snippet-only claims drop to Low confidence and surface in `uncertain_claims`.",
    "A demand proxy turns volume + recency + influence into a ranked, comparable score across markets.",
    "Dual radar (App Store + Webz) lets a team see opportunity in both iOS storefronts and review-blog/e-commerce/community sources.",
    "Relevance to a targeted problem: every shortlist is measured against YOUR budget and mandatory features, not a generic popularity list.",
], size=12.5, gap=9, bullet_color=TEAL)
footer(s, 4, 7)

# ================================ SLIDE 5 — ARCHITECTURE
s = slide()
header(s, "Architecture: FastAPI + LangGraph + PydanticAI + React", subtitle="Incremental Webz reinforcement of an existing auditable pipeline", num=5)
tiers = [
    ("Client", "React 19 + Vite + Auth0", "Webz Studio page · source tabs · dual radar · reading observability"),
    ("Gateway", "FastAPI async (127.0.0.1:8000)", "OpenAPI · JWT/OAuth2 · OpenTelemetry + Sentry · graceful 401/403"),
    ("Workflow", "LangGraph StateGraph + PydanticAI", "Requirement → Research → Retrieval → Ranking → Verification → Finalize"),
]
ty = 1.35
for name, tech, desc in tiers:
    rect(s, Inches(0.55), Inches(ty), Inches(4.0), Inches(1.6), fill=NAVY)
    rect(s, Inches(0.55), Inches(ty), Pt(4), Inches(1.6), fill=GOLD)
    txt(s, Inches(0.75), Inches(ty+0.12), Inches(3.6), Inches(0.4),
        [{"runs":[{"text":name,"size":15,"bold":True,"color":GOLD}],"space_after":0}])
    txt(s, Inches(0.75), Inches(ty+0.5), Inches(3.6), Inches(0.5),
        [{"runs":[{"text":tech,"size":11,"color":RGBColor(0xAF,0xC4,0xDE)}],"space_after":0}])
    rect(s, Inches(0.55), Inches(ty+1.6), Inches(4.0), Inches(1.5), fill=PALE)
    txt(s, Inches(0.75), Inches(ty+1.72), Inches(3.6), Inches(1.35),
        [{"runs":[{"text":desc,"size":11,"color":INK}],"space_after":0}])
    ty += 3.15
flow_y = 5.35
rect(s, Inches(4.7), Inches(flow_y), Inches(7.9), Inches(1.55), fill=CARD, line=RGBColor(0xDD,0xE3,0xEC))
steps = ["Catalog","Webz reviews","BM25 + Dense + RRF","MMR diversity","Retention"]
sm = 4.7
for i, st in enumerate(steps):
    rect(s, sm, flow_y+Inches(0.35), Inches(1.35), Inches(0.7), fill=BLUE if i % 2 == 0 else LBLUE)
    txt(s, sm, flow_y+0.48, Inches(1.35), Inches(0.5),
        [{"runs":[{"text":st,"size":11,"bold":True,"color":WHITE}],"align":PP_ALIGN.CENTER,"space_after":0}])
    if i < len(steps) - 1:
        ar = s.shapes.add_shape(MSO_SHAPE.CHEVRON, sm+Inches(1.35), flow_y+Inches(0.4), Inches(0.6), Inches(0.7))
        ar.fill.solid(); ar.fill.fore_color.rgb = GOLD; ar.line.fill.background()
    sm += 1.98
footer(s, 5, 7)

# ================================ SLIDE 6 — SIX FOLLOW-ON AREAS
s = slide()
header(s, "The six follow-on areas", subtitle="Webz cohort: turning the local review cache into a searchable, scoring, auditing layer", num=6)
areas = [
    ("Reading observability", "Ext extension log", "Source-fingerprint + per-extension reading log: which extension read which Webz review, how long, what flags it set — consistent with the evidence ledger."),
    ("Retrieval enrichment", "HybridRetriever + Webz", "Local corpus with CJK (ja)/TH/EN normalization, site_section/section_title boost fields, inverted domain_rank (smaller = more influential)."),
    ("AI agent evaluator", "PydanticAI EvidenceAdvisor", "Replaces the static verifier rule with structured EvidenceReview + confidence; strict-pass retry re-verifies on new evidence."),
    ("WebzScore demand proxy", "f(volume, reviewers, rank, recency, density)", "f(review_count, reviewers_count, domain_rank, recency, language_density); 41 recent reviews outranks 9 stale ones."),
    ("Dual radar", "App Store + Webz", "App Store (ios/de/jp) + Webz (th/br/jp/us); same market_opportunity() logic, different measurement dimensions; Studio source tab."),
    ("WebzAnalytics", "POST /api/webz/scan", "Per-market review volume, top sources, language density, freshness, delta from previous scan; feeds opportunity_scan and the Studio narrative."),
]
for i, (t, sub, d) in enumerate(areas):
    col = i % 2
    row = i // 2
    x = Inches(0.55) + col * Inches(6.2)
    y = Inches(1.35) + row * Inches(2.9)
    rect(s, x, y, Inches(6.0), Inches(2.75), fill=CARD, line=RGBColor(0xDD,0xE3,0xEC))
    rect(s, x, y, Inches(6.0), Pt(4), fill=GOLD if i % 2 else TEAL)
    txt(s, x+Inches(0.2), y+Inches(0.12), Inches(5.6), Inches(0.4),
        [{"runs":[{"text":t,"size":16,"bold":True,"color":NAVY}],"space_after":0}])
    txt(s, x+Inches(0.2), y+Inches(0.55), Inches(5.6), Inches(0.35),
        [{"runs":[{"text":sub,"size":12,"bold":True,"color":TEAL}],"space_after":0}])
    txt(s, x+Inches(0.2), y+Inches(0.95), Inches(5.65), Inches(1.7),
        [{"runs":[{"text":d,"size":12,"color":INK}],"space_after":0}])
footer(s, 6, 7)

# ================================ SLIDE 7 — WEBZ CORPUS + SCORING
s = slide()
header(s, "Webz corpus: 350 reviews, normalized & searchable", subtitle="Second corpus for the existing hybrid retriever — CJK/TH/EN + inverted domain rank", num=7)
card(s, Inches(0.55), Inches(1.35), Inches(6.0), Inches(2.6), "Corpus (webz_all_reviews.jsonl)",
    [{"runs":[{"text":"350 records across 5 markets: TH, BR, JP, US, IN","size":12.5,"color":INK}],"space_after":4},
     {"runs":[{"text":"210 Thai, 70 English, 35 Portuguese, 35 Japanese","size":12.5,"color":INK}],"space_after":4},
     {"runs":[{"text":"Domains: pantip.com, flipkart.com, boticario.com.br, eiga.com, steamcommunity.com","size":12.5,"color":INK}],"space_after":4},
     {"runs":[{"text":"Normalized: NFKC, CJK/TH/EN vocabulary, whitespace + punctuation collapsed","size":12.5,"color":INK}],"space_after":0}])
card(s, Inches(0.55), Inches(4.15), Inches(6.0), Inches(2.8), "Multimodal retrieval inputs",
    [{"runs":[{"text":"BM25 + dense over a single normalized document per review","size":12.5,"color":INK}],"space_after":4},
     {"runs":[{"text":"Boost fields: site_section / section_title (category, genre, authoritative section)","size":12.5,"color":INK}],"space_after":4},
     {"runs":[{"text":"inverted domain_rank: smaller = more influential (427 -> 0.996; 7563 -> 0.924)","size":12.5,"color":INK}],"space_after":4},
     {"runs":[{"text":"Scored candidates feed ranking + EvidenceAdvisor claims","size":12.5,"color":INK}],"space_after":0}])
rect(s, Inches(6.75), Inches(1.35), Inches(6.05), Inches(5.5), fill=NAVY)
rect(s, Inches(6.75), Inches(1.35), Inches(6.05), Pt(4), fill=GOLD)
txt(s, Inches(6.95), Inches(1.5), Inches(5.7), Inches(0.5),
    [{"runs":[{"text":"WebzScore = f(reviews, reviewers, rank, recency, density)","size":16,"bold":True,"color":GOLD}],"space_after":0}])
txt(s, Inches(6.95), Inches(2.05), Inches(5.65), Inches(4.7),
    [{"runs":[{"text":"volume","size":12,"bold":True,"color":LBLUE}],"space_after":1},
     {"runs":[{"text":"recency","size":12,"bold":True,"color":LBLUE}],"space_after":1},
     {"runs":[{"text":"reviewers","size":12,"bold":True,"color":LBLUE}],"space_after":1},
     {"runs":[{"text":"domain_rank","size":12,"bold":True,"color":LBLUE}],"space_after":1},
     {"runs":[{"text":"language_density","size":12,"bold":True,"color":LBLUE}],"space_after":8},
     {"runs":[{"text":"41 recent reviews -> WebzScore 47.4","size":15,"bold":True,"color":GOLD}],"space_after":2},
     {"runs":[{"text":"9 stale reviews      -> WebzScore 13.2","size":15,"bold":True,"color":GOLD}],"space_after":2},
     {"runs":[{"text":"41 recent reviews clearly outrank 9 stale ones.","size":12.5,"color":RGBColor(0xCF,0xDB,0xEC)}],"space_after":8},
     {"runs":[{"text":"Components are explicit and unit-testable so the radar can expose them per market.","size":12,"color":RGBColor(0x9F,0xB2,0xCE)}],"space_after":0}])
footer(s, 7, 7)

# ================================ SLIDE 8 — VERIFIER + DUAL RADAR
s = slide()
rect(s, Inches(0.55), Inches(1.35), Inches(6.0), Inches(5.5), fill=CARD, line=RGBColor(0xDD,0xE3,0xEC))
rect(s, Inches(0.55), Inches(1.35), Inches(6.0), Pt(4), fill=TEAL)
txt(s, Inches(0.75), Inches(1.5), Inches(5.6), Inches(0.5),
    [{"runs":[{"text":"AI agent evaluator -> PydanticAI EvidenceAdvisor","size":15,"bold":True,"color":TEAL}],"space_after":0}])
bullet_box(s, Inches(0.75), Inches(2.1), Inches(5.6), Inches(4.6), [
    "Replaces the static rule (product name appears on the page?) with structured EvidenceReview + confidence.",
    "How it works: retrieve Webz reviews -> EvidenceAdvisor checks claims against them -> returns EvidenceReview + confidence.",
    "LangGraph verification_node with strict=True now actually re-verifies on new evidence instead of re-running the same lookup.",
    "PydanticAI structured outputs validate the review, the findings, and per-claim confidence.",
    "Failures degrade to deterministic fallback with an audit note (no fabricated verdicts).",
], size=12, gap=8, bullet_color=TEAL)
rect(s, Inches(6.75), Inches(1.35), Inches(6.05), Inches(5.5), fill=NAVY)
rect(s, Inches(6.75), Inches(1.35), Inches(6.05), Pt(4), fill=GOLD)
txt(s, Inches(6.95), Inches(1.5), Inches(5.7), Inches(0.5),
    [{"runs":[{"text":"Dual cross-market opportunity radar","size":15,"bold":True,"color":GOLD}],"space_after":0}])
tbl_data = [
    ["Radar", "Markets", "Dimensions", "Measurement"],
    ["App Store", "ios · de · jp", "relevance / volume / difficulty", "Apple search demand proxy"],
    ["Webz", "th · br · jp · us", "volume, reviewers, domain rank, recency, language density", "WebzScore demand proxy"],
]
table(s, Inches(6.95), Inches(2.15), Inches(5.65), Inches(2.1), tbl_data, col_widths=[Inches(1.3), Inches(1.6), Inches(1.7), Inches(1.65)], fs=10)
txt(s, Inches(6.95), Inches(4.35), Inches(5.65), Inches(2.4),
    [{"runs":[{"text":"Studio page gains a source tab so the user switches between App Store and Webz views with the same opportunity_scan logic, different measurement dimensions.","size":12,"color":INK}],"space_after":6},
     {"runs":[{"text":"Why it matters","size":11,"bold":True,"color":TEAL}],"space_after":3},
     {"runs":[{"text":"Review-blog, e-commerce, and community sources already covered by Webz.io — a single catalog complements Apple's storefront-only view.","size":11.5,"color":INK}],"space_after":0}])
footer(s, 8, 7)

# ================================ SLIDE 9 — TECH STACK
s = slide()
header(s, "Tech stack: full dependency map", subtitle="FastAPI API + LangGraph + PydanticAI + React frontend + Webz layer", num=9)
rect(s, Inches(0.55), Inches(1.35), Inches(5.9), Inches(5.5), fill=CARD, line=RGBColor(0xDD,0xE3,0xEC))
rect(s, Inches(0.55), Inches(1.35), Inches(5.9), Pt(4), fill=BLUE)
txt(s, Inches(0.75), Inches(1.5), Inches(5.5), Inches(0.5),
    [{"runs":[{"text":"Backend","size":17,"bold":True,"color":BLUE}],"space_after":0}])
bullet_box(s, Inches(0.75), Inches(2.1), Inches(5.5), Inches(4.7), [
    ("FastAPI (0.110+) — async gateway, OpenAPI, graceful auth", 0, True, INK),
    ("uv + pyproject — uv, FastAPI, LangGraph, PydanticAI", 0, False, INK),
    ("LangGraph StateGraph — typed state + MemorySaver, nodes + routes + retry", 0, False, INK),
    ("PydanticAI — EvidenceAdvisor, RequirementAdvisor, ResearchAdvisor, RankingAdvisor", 0, False, INK),
    ("Retrieval: BM25 + dense + RRF + MMR, catalog + Webz corpus", 0, False, INK),
    ("LoRA / vLLM — open-weight adapter, OpenAI-compatible shim on Windows", 0, False, INK),
    ("SQLite stores: appstore, evidence ledger, workflow checkpoints, Webz analytics", 0, False, INK),
    ("OpenTelemetry + Sentry — traces, spans, audit events", 0, False, INK),
    ("Auth0 — JWT/OAuth2, RBAC scopes, rate limits", 0, False, INK),
    ("Webz: corpus, scoring, market analytics, routes, WebzStore", 0, True, TEAL),
], size=11.5, gap=4, bullet_color=BLUE)
rect(s, Inches(6.7), Inches(1.35), Inches(6.1), Inches(5.5), fill=CARD, line=RGBColor(0xDD,0xE3,0xEC))
rect(s, Inches(6.7), Inches(1.35), Inches(6.1), Pt(4), fill=TEAL)
txt(s, Inches(6.9), Inches(1.5), Inches(5.7), Inches(0.5),
    [{"runs":[{"text":"Frontend","size":17,"bold":True,"color":TEAL}],"space_after":0}])
bullet_box(s, Inches(6.9), Inches(2.1), Inches(5.7), Inches(4.7), [
    ("React 19 + Vite 6 — SPA with React Router 7", 0, True, INK),
    ("Auth0 ({@auth0/auth0-react}) — sign-in, session, scopes", 0, False, INK),
    ("Studio page — cross-market radar + source tabs + Webz view", 0, False, INK),
    ("Typescript + tsc — strict frontend build (tsc -b)", 0, False, INK),
    ("Vite dev on 127.0.0.1:5173 — HMR, fast iteration", 0, False, INK),
    ("Lucide React — icon set", 0, False, INK),
    ("FastAPI client + API types — typed fetch helpers + response models", 0, False, INK),
    ("Webz Studio payload + source-selector UI + reading-log UI", 0, True, TEAL),
], size=11.5, gap=4, bullet_color=TEAL)
footer(s, 9, 7)

# ================================ SLIDE 10 — METRICS / COMPARISON
s = slide()
header(s, "Metrics: demand proxy, volume, and freshness", subtitle="WebzScore carries the recommendation composite from review evidence", num=10)
card(s, Inches(0.55), Inches(1.35), Inches(5.9), Inches(2.7), "Demand proxy comparison",
    [{"runs":[{"text":"41 recent reviews -> WebzScore","size":13,"bold":True,"color":NAVY}],"space_after":3},
     {"runs":[{"text":"volume 41.0 · recency 95.8 · reviewers 0.0 · domain_rank 0.0 · language_density 100.0","size":12,"color":INK}],"space_after":3},
     {"runs":[{"text":"Composite score: 47.4","size":14,"bold":True,"color":TEAL}],"space_after":3},
     {"runs":[{"text":"9 stale reviews      -> WebzScore 13.2","size":13,"color":INK}],"space_after":0}])
card(s, Inches(0.55), Inches(4.25), Inches(5.9), Inches(2.45), "Per-market raw review volume",
    [{"runs":[{"text":"pantip.com · flipkart.com · boticario.com.br · eiga.com · steamcommunity.com","size":12,"color":INK}],"space_after":3},
     {"runs":[{"text":"TH 210 · IN 35 · BR 35 · JP 35 · US 35","size":12.5,"bold":True,"color":NAVY}],"space_after":3},
     {"runs":[{"text":"5 countries, 5 domains, 4 languages — a thin, emerging cohort, not a fully-populated market yet.","size":11,"color":GREY}],"space_after":0}])
rect(s, Inches(6.7), Inches(1.35), Inches(6.1), Inches(2.7), fill=NAVY)
rect(s, Inches(6.7), Inches(1.35), Inches(6.1), Pt(4), fill=GOLD)
txt(s, Inches(6.9), Inches(1.5), Inches(5.7), Inches(0.5),
    [{"runs":[{"text":"Freshness & deltas","size":17,"bold":True,"color":GOLD}],"space_after":0}])
bullet_box(s, Inches(6.9), Inches(2.1), Inches(5.7), Inches(1.9), [
    "Scan stores per-market volume, top sources, language density, freshness (min/max days), total reviews.",
    "Delta from previous scan: count differences per country and total — feeds opportunity_scan and the Studio narrative.",
], size=11.5, gap=6, bullet_color=GOLD)
rect(s, Inches(6.7), Inches(4.25), Inches(6.1), Inches(2.5), fill=NAVY)
rect(s, Inches(6.7), Inches(4.25), Inches(6.1), Pt(4), fill=GOLD)
txt(s, Inches(6.9), Inches(4.4), Inches(5.7), Inches(0.4),
    [{"runs":[{"text":"Why it matters for the product decision","size":13,"bold":True,"color":GOLD}],"space_after":0}])
table(s, Inches(6.9), Inches(4.85), Inches(5.65), Inches(1.8), [
    ["Signals", "Signal", "Verdict"],
    ["Volume", "41 recent reviews", "Strong demand"],
    ["Freshness", "crawled 2026-11-27", "Current"],
    ["Influence", "inverted domain_rank", "Credible"],
    ["Language", "single-language density", "Focused"],
], col_widths=[Inches(1.4), Inches(2.7), Inches(1.55)], fs=11)
footer(s, 10, 7)

# ================================ SLIDE 11 — NEXT STEPS
s = slide()
header(s, "Next steps: from prototype to production", subtitle="Closing the loop on observability, analytics, and deployment", num=11)
rect(s, Inches(0.55), Inches(1.35), Inches(6.0), Inches(5.5), fill=TEAL)
rect(s, Inches(0.55), Inches(1.35), Inches(6.0), Pt(4), fill=WHITE)
txt(s, Inches(0.75), Inches(1.5), Inches(5.6), Inches(0.5),
    [{"runs":[{"text":"Done","size":18,"bold":True,"color":WHITE}],"space_after":0}])
bullet_box(s, Inches(0.75), Inches(2.15), Inches(5.6), Inches(4.6), [
    "Browser-extension reading log: source-fingerprint + per-extension reading log (what/when/flags), consistent with evidence ledger.",
    "Retrieval enrichment: Webz reviews as a second corpus — CJK/TH/EN normalization, site_section/section_title boost, inverted domain_rank.",
    "AI agent evaluator: EvidenceAdvisor returns structured EvidenceReview + confidence; LangGraph strict-pass retry re-verifies on new evidence.",
    "Scoring: WebzScore = f(review_count, reviewers, domain_rank, recency, language_density) carried through the recommendation composite (41 recent > 9 stale).",
    "Dual radar: App Store (ios/de/jp) + Webz (th/br/jp/us), same market_opportunity() logic, different dimensions; Studio source tab.",
    "WebzAnalytics: per-market volume, top sources, language density, freshness, delta from previous scan; feeds opportunity_scan.",
], size=11.5, gap=6, bullet_color=WHITE)
rect(s, Inches(6.7), Inches(1.35), Inches(6.1), Inches(5.5), fill=CARD, line=RGBColor(0xDD,0xE3,0xEC))
rect(s, Inches(6.7), Inches(1.35), Inches(6.1), Pt(4), fill=BLUE)
txt(s, Inches(6.9), Inches(1.5), Inches(5.7), Inches(0.5),
    [{"runs":[{"text":"Next steps & risks","size":17,"bold":True,"color":BLUE}],"space_after":0}])
bullet_box(s, Inches(6.9), Inches(2.1), Inches(5.7), Inches(4.6), [
    ("Productionize the reading log: persist in D1, scope by extension + user", 0, False, INK),
    ("Scale Webz corpus: add more markets, enrich section_category taxonomy", 0, False, INK),
    ("PydanticAI EvidenceAdvisor: add live re-fetch + confidence calibration", 0, False, INK),
    ("Dual radar: add more markets, per-market opportunity scoring with volume tail", 0, False, INK),
    ("WebzAnalytics: scheduled scans + alert on delta thresholds", 0, False, INK),
    ("Performance: corpus indexing, dense vector caching, retrieval cache", 0, False, INK),
    ("Testing: the Webz retriever/search is unit-tested against the local cache; live Webz API remains 402-payment-blocked (operator-side limit, not a project issue).", 0, False, GREY),
    ("Deployment: GitHub push complete — code is live; real Webz token + balance needed for live API", 0, False, GREY),
], size=11.5, gap=5, bullet_color=BLUE)
footer(s, 11, 7)

prs.save("Webz_Cohort_Project_Presentation.pptx")
print("saved Webz_Cohort_Project_Presentation.pptx")
print("slides:", len(prs.slides._sldIdLst))
