"""Komponen tampilan: gaya, kartu, format angka Indonesia, dan tema grafik Plotly.

Palet Arva Atelier dipertahankan (krem, terakota, slate, teal, emas). Warna terakota untuk TEKS memakai TERRA_TXT
karena #C55A11 di atas putih hanya 4,33:1 (di bawah 4,5:1); TERRA tetap dipakai untuk batang, garis, dan bidang.
"""
import pandas as pd
import streamlit as st

TERRA, SLATE, TEAL, GOLD, PLUM, GREY = "#C55A11", "#44546A", "#2E8B8B", "#BF9000", "#8E5572", "#8C8C8C"
TERRA_TXT, MUTED, INK = "#A8480B", "#5B6670", "#1F2933"
PALETTE = [TERRA, SLATE, TEAL, GOLD, PLUM, GREY]
CAT_COLORS = {"Feminine": TERRA, "Masculine": SLATE, "Children": TEAL}
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
BULAN_PENUH = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
html, body, [class*="css"], .stMarkdown, .stApp { font-family: 'Inter', 'Segoe UI', system-ui, sans-serif; }
.stApp { background: #F6F3EE; }
.block-container { padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1240px; }
header[data-testid="stHeader"] { background: transparent; }
h1 { font-weight: 700; letter-spacing: -0.025em; font-size: 2rem !important; margin-bottom: 0.1rem; color: #1F2933; }
h2, h3 { font-weight: 600; letter-spacing: -0.01em; }

/* sidebar gelap: identitas toko di atas menu */
[data-testid="stSidebarContent"] { display: flex; flex-direction: column; }
[data-testid="stSidebarHeader"] { order: -2; height: auto; min-height: 0; padding: 0.6rem 1rem 0 1rem; margin-bottom: 0; }
[data-testid="stSidebarUserContent"] { order: -1; padding-top: 0; padding-bottom: 0; }
[data-testid="stSidebarUserContent"] [data-testid="stVerticalBlock"] { gap: 0; }
[data-testid="stSidebarNav"] { order: 0; padding-top: 1.2rem; }
[data-testid="stSidebar"] { background: #1F2933; border-right: none; }
[data-testid="stSidebar"] * { color: #E6E1D8; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] * { color: #A9B2BC; }
[data-testid="stSidebarNav"] a { border-radius: 10px; padding: 2px 6px; }
[data-testid="stSidebarNav"] a:hover { background: rgba(255,255,255,0.08); }
[data-testid="stSidebarNav"] a[aria-current="page"] { background: #C55A11; }
[data-testid="stSidebarNav"] a[aria-current="page"] * { color: #FFFFFF; font-weight: 600; }
.brand { font-size: 1.15rem; font-weight: 700; letter-spacing: -0.01em; color: #FFFFFF; margin: 0 0 2px 0; line-height: 1.3; }
.brand-sub, .brand-meta { font-size: 0.85rem; color: #A9B2BC; margin: 0; line-height: 1.5; }

.stMarkdown p.page-sub, .page-sub { color: #5B6670; font-size: 1rem; margin: 0 0 0.4rem 0; }
.stMarkdown p.page-scope, .page-scope { display: inline-block; background: #FFFFFF; border: 1px solid #E4DDD1; color: #1F2933;
  font-size: 0.88rem; font-weight: 600; padding: 4px 12px; border-radius: 999px; margin: 0.2rem 0 1rem 0; }

.stMarkdown p.headline, .headline { font-size: 1.35rem !important; line-height: 1.4; font-weight: 600; color: #1F2933; margin: 0.4rem 0 1.1rem 0; max-width: 62rem; }
.headline b { color: #A8480B; font-weight: 700; }

/* grid kartu angka: semua kartu sama tinggi, rapi di semua lebar */
.kgrid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin: 0.4rem 0 0.6rem 0; }
.kgrid.c3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.kgrid.c2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.kcard { background: #FFFFFF; border-radius: 16px; padding: 18px 20px; box-shadow: 0 1px 2px rgba(31,41,51,.06), 0 6px 18px rgba(31,41,51,.05);
  display: flex; flex-direction: column; gap: 4px; min-height: 148px; }
.kcard .lbl { font-size: 0.86rem; font-weight: 600; color: #5B6670; }
.kcard .val { font-size: 1.7rem; font-weight: 700; color: #1F2933; line-height: 1.15; letter-spacing: -0.02em; white-space: nowrap; }
.kcard .sub { font-size: 0.85rem; color: #5B6670; margin-top: auto; }
.kcard svg { margin-top: 6px; display: block; }
.kcard.dark { background: #1F2933; }
.kcard.dark .lbl, .kcard.dark .sub { color: #C9D0D8; }
.kcard.dark .val { color: #FFFFFF; font-size: 2.1rem; }
.kcard.dark .chip.up { background: #DDF3E8; } .kcard.dark .chip.down { background: #FBE7E2; } .kcard.dark .chip.flat { background: #ECE8E0; }

.chip { display: inline-block; padding: 1px 8px; border-radius: 6px; font-size: 0.82rem; font-weight: 600; margin-right: 6px; }
.chip.up { background: #E3F2EC; color: #17694B; } .chip.down { background: #FBE7E2; color: #A23A21; }
.chip.flat { background: #ECE8E0; color: #4A545D; }

.note { background: #FFFFFF; padding: 12px 16px; border-radius: 12px; color: #2B2B2B; font-size: 0.95rem; margin: 0.7rem 0 1rem 0;
  box-shadow: 0 1px 2px rgba(31,41,51,.06); }
.note.info { background: #EEF2F7; } .note.warn { background: #FFF6E5; }
.note .tag { display: block; font-size: 0.78rem; font-weight: 700; letter-spacing: 0.04em; color: #5B6670; margin-bottom: 2px; }

.section { margin-top: 2.1rem; margin-bottom: 0.5rem; }
.section h3 { margin: 0; font-size: 1.2rem; color: #1F2933; }
.section .scope { color: #5B6670; font-weight: 500; font-size: 0.95rem; }
.section p { color: #5B6670; margin: 2px 0 0 0; font-size: 0.93rem; }

.pair { display: flex; gap: 14px; flex-wrap: wrap; }
.pair .side { flex: 1 1 220px; background: #FFFFFF; border-radius: 16px; padding: 18px 20px; box-shadow: 0 1px 2px rgba(31,41,51,.06), 0 6px 18px rgba(31,41,51,.05); }
.pair .side.win { outline: 2px solid #C55A11; }
.pair .lab { font-size: 0.88rem; font-weight: 600; color: #5B6670; }
.pair .num { font-size: 1.8rem; font-weight: 700; color: #1F2933; margin: 2px 0; line-height: 1.15; letter-spacing: -0.02em; }
.pair .cap { font-size: 0.85rem; color: #5B6670; }
.pair .cap.good { color: #A8480B; font-weight: 700; }

.mcard { background: #FFFFFF; border-radius: 16px; padding: 16px 18px; min-height: 19rem; box-shadow: 0 1px 2px rgba(31,41,51,.06), 0 6px 18px rgba(31,41,51,.05); }
@media (max-width: 640px) { .mcard { min-height: 0; } }
.mcard .mname { min-height: 2.6rem; font-size: 1rem; font-weight: 700; color: #1F2933; }
.mcard .mcode { font-size: 0.8rem; font-weight: 600; color: #5B6670; margin-left: 6px; }
.mcard .mrow { display: flex; gap: 8px; margin: 10px 0 8px 0; }
.mcard .mside { flex: 1; border-radius: 10px; padding: 8px 10px; background: #F6F2EA; }
.mcard .mside.win { background: #FFF1E4; outline: 2px solid #C55A11; }
.mcard .mlab { font-size: 0.8rem; color: #5B6670; font-weight: 600; }
.mcard .mval { white-space: nowrap; font-size: 1.1rem; font-weight: 700; color: #1F2933; line-height: 1.2; }
.mcard .mwin { font-size: 0.78rem; font-weight: 700; color: #A8480B; }
.mcard .mtext { font-size: 0.9rem; color: #2B2B2B; margin: 6px 0 0 0; line-height: 1.45; }

.rowlist { background: #FFFFFF; border-radius: 16px; padding: 4px 18px; box-shadow: 0 1px 2px rgba(31,41,51,.06), 0 6px 18px rgba(31,41,51,.05); }
.rowlist .r { display: flex; justify-content: space-between; gap: 12px; padding: 10px 0; border-bottom: 1px solid #F0EBE2; font-size: 0.95rem; }
.rowlist .r:last-child { border-bottom: none; }
.rowlist .r span:last-child { font-weight: 700; color: #1F2933; }

/* tabel ringkas: angka rata kanan, format Indonesia */
.dtable { background: #FFFFFF; border-radius: 16px; overflow-x: auto; box-shadow: 0 1px 2px rgba(31,41,51,.06), 0 6px 18px rgba(31,41,51,.05); }
.dtable table { width: 100%; border-collapse: collapse; font-size: 0.93rem; }
.dtable th { position: sticky; top: 0; background: #FFFFFF; text-align: left; font-weight: 600; color: #5B6670; padding: 12px 16px; border-bottom: 1px solid #ECE7DF; white-space: nowrap; }
.dtable td { padding: 11px 16px; border-bottom: 1px solid #F3EFE7; color: #1F2933; white-space: nowrap; }
.dtable tr:last-child td { border-bottom: none; }
.dtable .num { text-align: right; font-variant-numeric: tabular-nums; }
.dtable th.num { text-align: right; }

div[data-testid="stPlotlyChart"] { background: #FFFFFF; border-radius: 16px; padding: 10px 12px; box-shadow: 0 1px 2px rgba(31,41,51,.06), 0 6px 18px rgba(31,41,51,.05); }
div[data-testid="stDataFrame"] { border-radius: 16px; overflow: hidden; box-shadow: 0 1px 2px rgba(31,41,51,.06), 0 6px 18px rgba(31,41,51,.05); }
button:focus-visible, a:focus-visible, [role="button"]:focus-visible { outline: 3px solid #1F6FB2 !important; outline-offset: 2px; }
@media (max-width: 900px) { .kgrid { grid-template-columns: repeat(2, minmax(0, 1fr)); } .kgrid.c3 { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 520px) { .kgrid, .kgrid.c3, .kgrid.c2 { grid-template-columns: 1fr; } .kcard .val { font-size: 1.5rem; } .headline { font-size: 1.15rem !important; } }
</style>
"""


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


# ------------------------------------------------------------------ format angka (gaya Indonesia: titik ribuan, koma desimal)
def _swap(s: str) -> str:
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def num(x, dec=0) -> str:
    return "-" if x is None or pd.isna(x) else _swap(f"{x:,.{dec}f}")


def rp(x, dec=2) -> str:
    """Rupiah ringkas: Rp4,41 triliun / Rp6,5 miliar / Rp820 juta."""
    if x is None or pd.isna(x):
        return "-"
    a = abs(x)
    if a >= 1e12:
        return f"Rp{_swap(f'{x/1e12:,.{dec}f}')} triliun"
    if a >= 1e9:
        return f"Rp{_swap(f'{x/1e9:,.{dec}f}')} miliar"
    if a >= 1e6:
        return f"Rp{_swap(f'{x/1e6:,.0f}')} juta"
    return f"Rp{_swap(f'{x:,.0f}')}"


def pct(x, dec=1) -> str:
    return "-" if x is None or pd.isna(x) else _swap(f"{x:,.{dec}f}") + "%"


def ringkas(x, dec=2) -> str:
    """Angka besar tanpa simbol mata uang: 101,97 juta / 1,72 triliun."""
    if x is None or pd.isna(x):
        return "-"
    for batas, nama in ((1e12, "triliun"), (1e9, "miliar"), (1e6, "juta")):
        if abs(x) >= batas:
            return f"{_swap(f'{x / batas:,.{dec}f}')} {nama}"
    return num(x)


def tgl(ts) -> str:
    return f"{ts.day} {BULAN[ts.month - 1]} {ts.year}"


def month_label(ts) -> str:
    return f"{BULAN[ts.month - 1]} {ts.year}"


# ------------------------------------------------------------------ komponen
def header(title: str, subtitle: str = "", scope: str = ""):
    st.markdown(f"# {title}")
    if subtitle:
        st.markdown(f'<p class="page-sub">{subtitle}</p>', unsafe_allow_html=True)
    if scope:
        st.markdown(f'<p class="page-scope">{scope}</p>', unsafe_allow_html=True)


def headline(text: str):
    st.markdown(f'<p class="headline">{text}</p>', unsafe_allow_html=True)


def section(title: str, scope: str = "", text: str = ""):
    """Judul bagian. `scope` menyebut cakupan data bagian itu (mis. 'Seluruh periode') tepat di samping judul."""
    s = f' <span class="scope">&middot; {scope}</span>' if scope else ""
    p = f"<p>{text}</p>" if text else ""
    st.markdown(f'<div class="section"><h3>{title}{s}</h3>{p}</div>', unsafe_allow_html=True)


def note(text: str, kind: str = "", tag: str = ""):
    label = f'<span class="tag">{tag}</span>' if tag else ""
    st.markdown(f'<div class="note {kind}">{label}{text}</div>', unsafe_allow_html=True)


def _chip(delta, good_when_up=True) -> str:
    if delta is None or pd.isna(delta):
        return ""
    if abs(delta) < 0.05:
        return '<span class="chip flat">tidak berubah</span>'
    up = delta > 0
    cls = "up" if (up == good_when_up) else "down"
    return f'<span class="chip {cls}">{"naik" if up else "turun"} {pct(abs(delta))}</span>'


def spark(values, color="#C55A11", w=200, h=34):
    """Garis kecil tren (SVG). Hanya penjelas arah tren: angka sebenarnya ada di grafik di bawahnya."""
    v = [float(x) for x in values if x is not None and not pd.isna(x)]
    if len(v) < 3:
        return ""
    lo, hi = min(v), max(v)
    span = (hi - lo) or 1.0
    pts = " ".join(f"{i * w / (len(v) - 1):.1f},{h - 3 - (x - lo) / span * (h - 6):.1f}" for i, x in enumerate(v))
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" preserveAspectRatio="none" aria-hidden="true">'
            f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/></svg>')


def kgrid(cards, cols=4):
    """Grid kartu angka. cards: [dict(label, value, sub, delta, good_when_up, dark, spark)]. Semua kartu sama tinggi."""
    html = ""
    for c in cards:
        sp = spark(c["spark"], "#F2A36B" if c.get("dark") else "#C55A11") if c.get("spark") is not None else ""
        html += (f'<div class="kcard{" dark" if c.get("dark") else ""}"><div class="lbl">{c["label"]}</div>'
                 f'<div class="val">{c["value"]}</div>{sp}'
                 f'<div class="sub">{_chip(c.get("delta"), c.get("good_when_up", True))}{c.get("sub", "")}</div></div>')
    cls = {3: " c3", 2: " c2"}.get(cols, "")
    st.markdown(f'<div class="kgrid{cls}">{html}</div>', unsafe_allow_html=True)


def stat(col, label, value, sub="", delta=None, good_when_up=True):
    """Satu kartu di dalam kolom (dipakai bila kartu perlu berdiri sendiri)."""
    with col:
        kgrid([dict(label=label, value=value, sub=sub, delta=delta, good_when_up=good_when_up)], cols=1)


def pair(items):
    """Pasangan angka berdampingan. items: [(label, nilai, keterangan, menang)]."""
    html = "".join(
        f'<div class="side{" win" if w else ""}"><div class="lab">{lab}</div><div class="num">{val}</div>'
        f'<div class="cap{" good" if w else ""}">{cap}</div></div>' for lab, val, cap, w in items)
    st.markdown(f'<div class="pair">{html}</div>', unsafe_allow_html=True)


def metric_card(col, name: str, code: str, left, right, verdict: str, text: str):
    """Kartu metrik: dua nilai berdampingan (label, nilai, menang) + kalimat arti dengan angka perbandingan."""
    def side(lab, val, win):
        w = '<div class="mwin">lebih baik</div>' if win else ""
        return f'<div class="mside{" win" if win else ""}"><div class="mlab">{lab}</div><div class="mval">{val}</div>{w}</div>'
    col.markdown(f'<div class="mcard"><div class="mname">{name}<span class="mcode">{code}</span></div>'
                 f'<div class="mrow">{side(*left)}{side(*right)}</div>'
                 f'<div class="mtext"><b>{verdict}</b> {text}</div></div>', unsafe_allow_html=True)


def rowlist(rows):
    html = "".join(f'<div class="r"><span>{a}</span><span>{b}</span></div>' for a, b in rows)
    st.markdown(f'<div class="rowlist">{html}</div>', unsafe_allow_html=True)


def table(headers, rows, numeric=(), height=None):
    """Tabel HTML sederhana. `numeric` berisi indeks kolom yang rata kanan. `height` (px) membuat tabel bisa digulir."""
    th = "".join(f'<th class="{"num" if i in numeric else ""}">{h}</th>' for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(f'<td class="{"num" if i in numeric else ""}">{c}</td>' for i, c in enumerate(r)) + "</tr>" for r in rows)
    box = f' style="max-height:{height}px; overflow-y:auto"' if height else ""
    st.markdown(f'<div class="dtable"{box}><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>', unsafe_allow_html=True)


def style_fig(fig, height=360, legend=True, hover="x unified"):
    fig.update_layout(
        template="plotly_white", height=height, margin=dict(l=8, r=12, t=14, b=8),
        font=dict(family="Inter, Segoe UI, sans-serif", size=13, color=INK),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", colorway=PALETTE,
        hovermode=hover, showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title_text=""),
    )
    fig.update_xaxes(showgrid=False, linecolor="#D9D4CC")
    fig.update_yaxes(gridcolor="#ECE7DF", zeroline=False)
    return fig


def show(fig):
    st.plotly_chart(fig, config={"displayModeBar": False})