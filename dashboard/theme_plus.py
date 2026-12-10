"""Lapisan tampilan tambahan di atas ui.py: banner, judul bagian bernomor, kalimat inti berkartu, tab berbentuk pil, dan latar berlapis.

Tidak mengubah isi ui.py. apply() menambah CSS di atas CSS lama dan mengganti header, section, note, dan style_fig pada
modul ui dengan versi baru yang tanda tangannya sama dengan aslinya.
"""
import html

import streamlit as st

from dashboard import ui

PAGE_ICONS = [("ringkasan", "dashboard"), ("promo", "sell"), ("pelanggan", "groups"), ("pemasok", "factory"),
              ("kurs", "currency_exchange"), ("prediksi", "query_stats"), ("kualitas", "verified")]

EXTRA_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Material+Symbols+Rounded:opsz,wght,FILL,GRAD@20..48,400,1,0&display=swap');
:root { --tp-line: #E8E1D6; --tp-shadow: 0 1px 2px rgba(31,41,51,.06), 0 6px 18px rgba(31,41,51,.05);
        --tp-shadow-up: 0 2px 4px rgba(31,41,51,.06), 0 12px 26px rgba(110,48,16,.12); }
.ms { font-family: 'Material Symbols Rounded'; font-weight: 400; font-style: normal; line-height: 1; letter-spacing: normal;
      text-transform: none; display: inline-block; white-space: nowrap; font-feature-settings: 'liga';
      -webkit-font-smoothing: antialiased; font-size: 22px; vertical-align: middle; width: 1em; height: 1em; overflow: hidden; }

/* latar halaman berlapis: wash krem hangat di atas, memudar ke warna dasar */
.stApp { background: linear-gradient(180deg, #F1E8DB 0, #F6F3EE 380px) no-repeat, #F6F3EE !important; }

/* banner halaman: gradasi hangat + motif garis kain (pinstripe) + ikon besar samar */
.hero { position: relative; display: flex; align-items: center; gap: 18px; padding: 26px 28px; margin: 0 0 1rem 0; border-radius: 20px;
        color: #fff; overflow: hidden; box-shadow: 0 14px 32px rgba(110,48,16,.24);
        background: repeating-linear-gradient(115deg, rgba(255,255,255,.07) 0 1px, transparent 1px 14px),
                    linear-gradient(120deg, #A94A0B 0%, #8A3C0E 55%, #6E3010 100%); }
.hero-ico { position: relative; z-index: 1; flex: 0 0 auto; width: 58px; height: 58px; border-radius: 16px; display: grid; place-items: center;
            background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.30); }
.hero-ico .ms { font-size: 32px; color: #fff; }
.hero-mark { position: absolute; right: 10px; bottom: -34px; opacity: .10; pointer-events: none; }
.hero-mark .ms { font-size: 170px; color: #fff; }
.hero-txt { position: relative; z-index: 1; min-width: 0; }
.hero h1 { margin: 0 !important; padding: 0 !important; color: #fff !important; font-size: 1.9rem !important;
           font-weight: 700; letter-spacing: -0.025em; line-height: 1.2; }
.hero p { margin: 5px 0 0 0 !important; color: rgba(255,255,255,.93) !important; font-size: 1rem; line-height: 1.45; max-width: 62ch; }

/* label cakupan data di bawah banner */
.page-scope::before { content: "date_range"; font-family: 'Material Symbols Rounded'; font-feature-settings: 'liga';
                      font-size: 18px; vertical-align: -4px; margin-right: 6px; color: #A8480B; }

/* judul bagian: nomor bergaya editorial, pil cakupan data, dan garis aksen pendek */
[data-testid="stMainBlockContainer"], .block-container { counter-reset: sec; }
.section { counter-increment: sec; margin-top: 2.8rem !important; margin-bottom: .7rem !important; padding-top: 1.3rem;
           border-top: none !important;
           background: linear-gradient(90deg, #A94A0B 0 56px, #E3DACB 56px 100%) top left / 100% 3px no-repeat; }
.sec-row { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.sec-no { flex: 0 0 auto; width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; color: #fff;
          font-weight: 700; font-size: .95rem; letter-spacing: .02em; background: linear-gradient(135deg, #A94A0B, #6E3010);
          box-shadow: 0 5px 12px rgba(110,48,16,.28); }
.sec-no::before { content: counter(sec, decimal-leading-zero); }
.section .sec-row h3 { margin: 0 !important; font-size: 1.32rem !important; letter-spacing: -0.015em; color: #1F2933; }
.sec-scope { display: inline-flex; align-items: center; gap: 5px; padding: 3px 12px 3px 9px; border-radius: 999px; background: #fff;
             border: 1px solid var(--tp-line); font-size: .8rem; font-weight: 600; color: #4A545D; }
.sec-scope .ms { font-size: 15px; color: #A8480B; }
.section > p { margin: 8px 0 0 54px !important; }

/* kalimat inti: kartu sorotan */
.stMarkdown p.headline, .headline { background: #fff; border: 1px solid var(--tp-line); border-radius: 18px;
        padding: 16px 24px 18px 24px !important; box-shadow: var(--tp-shadow); margin: .5rem 0 1.2rem 0 !important; }
.headline::before { content: "Sorotan"; display: block; font-size: .72rem; font-weight: 700; letter-spacing: .09em;
                    text-transform: uppercase; color: #A8480B; margin-bottom: 4px; }
.headline b { background: linear-gradient(transparent 60%, #FBE3CF 60%); padding: 0 2px; border-radius: 2px; }

/* catatan berikon (memakai .note dan .tag milik ui.py) */
.note { display: flex; gap: 12px; align-items: flex-start; border: 1px solid #F0D9C4; background: #FFF6EE; border-radius: 16px; line-height: 1.55;
        padding: 14px 18px !important; }
.note .ms { flex: 0 0 auto; font-size: 22px; color: #A8480B; margin-top: 1px; }
.note.info { border-color: #D6DEE8; background: #EEF2F7; } .note.info .ms { color: #44546A; }
.note.warn { border-color: #EBDDA8; background: #FFF6E5; } .note.warn .ms { color: #8A5A00; }

/* kartu angka: ikon di sudut, latar sedikit hangat */
.kcard:not(.dark) { background: linear-gradient(180deg, #FFFFFF 0%, #FFFBF7 100%); border: 1px solid #EFE7DA; }
.kcard .lbl { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.kcard .kico { flex: 0 0 auto; width: 36px; height: 36px; border-radius: 11px; display: grid; place-items: center; background: #FFF1E4; color: #A8480B; }
.kcard .kico .ms { font-size: 21px; }
.kcard.dark { background: repeating-linear-gradient(115deg, rgba(255,255,255,.04) 0 1px, transparent 1px 12px), #1F2933; }
.kcard.dark .kico { background: rgba(255,255,255,.14); color: #F2A36B; }

/* tab berbentuk pil */
div[data-baseweb="tab-list"] { background: #EFE8DC; border-radius: 13px; padding: 4px; gap: 4px; width: fit-content; max-width: 100%; }
button[data-baseweb="tab"] { border-radius: 10px; padding: 6px 18px; height: auto; background: transparent; font-weight: 600; }
button[data-baseweb="tab"][aria-selected="true"] { background: #fff; box-shadow: 0 1px 3px rgba(31,41,51,.14); color: #A8480B; }
div[data-baseweb="tab-highlight"], div[data-baseweb="tab-border"] { display: none; }

/* kontrol isian lebih lembut */
div[data-baseweb="select"] > div, div[data-baseweb="input"] > div { border-radius: 12px; }

/* kartu filter periode (dibuat oleh filters.period_bar) */
.st-key-filter_bar { background: #fff; border: 1px solid var(--tp-line); border-radius: 18px; padding: 14px 18px 8px 18px;
                     box-shadow: var(--tp-shadow); margin-bottom: .6rem; }
.filter-label { display: flex; align-items: center; gap: 6px; margin: 0 0 4px 0 !important; font-size: .8rem; font-weight: 700;
                letter-spacing: .05em; text-transform: uppercase; color: #5B6670; }
.filter-label .ms { font-size: 18px; color: #A8480B; }

/* tabel ringkas */
.dtable tbody tr:hover td { background: #FFF8F1; }
.dtable th { border-bottom: 2px solid #F0D9C4; }

/* sidebar gelap: logo "A" di samping nama toko (memakai .brand, .brand-sub, .brand-meta dari app.py) */
p.brand { position: relative; padding-left: 54px !important; min-height: 22px; }
p.brand::before { content: "A"; position: absolute; left: 0; top: 0; width: 42px; height: 42px; border-radius: 12px; display: grid;
                  place-items: center; color: #fff; font-weight: 700; font-size: 1.15rem;
                  background: linear-gradient(135deg, #C55A11, #8A3C0E); box-shadow: 0 4px 10px rgba(0,0,0,.30); }
p.brand-sub { padding-left: 54px !important; min-height: 20px; }
p.brand-meta { margin-top: 12px !important; padding: 8px 12px !important; border-radius: 12px;
               background: rgba(255,255,255,.07); border: 1px solid rgba(255,255,255,.12); }

/* interaksi */
button, [role="tab"], [role="radio"], label, summary { cursor: pointer; }
@media (prefers-reduced-motion: no-preference) {
  .kcard, .mcard, .pair .side, .headline, div[data-testid="stPlotlyChart"] { transition: transform .18s ease, box-shadow .18s ease; }
  .kcard:hover, .mcard:hover, .pair .side:hover, .headline:hover, div[data-testid="stPlotlyChart"]:hover { box-shadow: var(--tp-shadow-up); }
  .kcard:hover, .mcard:hover { transform: translateY(-3px); }
  .hero, .kcard, .note, .mcard, .headline { animation: tp-rise .45s ease both; }
  @keyframes tp-rise { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
}
@media (max-width: 780px) {
  .hero { padding: 20px; } .hero h1 { font-size: 1.45rem !important; } .hero-mark { display: none; }
  .section > p { margin-left: 0 !important; }
}
</style>
"""


def _ms(name: str) -> str:
    return f'<span class="ms" aria-hidden="true">{name}</span>'


def header(title: str, subtitle: str = "", scope: str = ""):
    """Banner halaman dengan ikon dari kata kunci judul. Tanda tangan sama dengan ui.header asli."""
    icon = next((ic for key, ic in PAGE_ICONS if key in title.lower()), "insights")
    sub = f"<p>{subtitle}</p>" if subtitle else ""
    st.markdown(f'<div class="hero"><div class="hero-mark">{_ms(icon)}</div><div class="hero-ico">{_ms(icon)}</div>'
                f'<div class="hero-txt"><h1>{html.escape(title)}</h1>{sub}</div></div>', unsafe_allow_html=True)
    if scope:
        st.markdown(f'<p class="page-scope">{scope}</p>', unsafe_allow_html=True)


def section(title: str, scope: str = "", text: str = ""):
    """Judul bagian bernomor dengan pil cakupan data. Tanda tangan sama dengan ui.section asli."""
    pill = f'<span class="sec-scope">{_ms("calendar_month")}{scope}</span>' if scope else ""
    p = f"<p>{text}</p>" if text else ""
    st.markdown(f'<div class="section"><div class="sec-row"><span class="sec-no" aria-hidden="true"></span>'
                f'<h3>{title}</h3>{pill}</div>{p}</div>', unsafe_allow_html=True)


def note(text: str, kind: str = "", tag: str = ""):
    """Catatan berikon. Tanda tangan sama dengan ui.note asli."""
    icon = {"info": "lightbulb", "warn": "warning"}.get(kind, "tips_and_updates")
    label = f'<span class="tag">{tag}</span>' if tag else ""
    st.markdown(f'<div class="note {kind}">{_ms(icon)}<div>{label}{text}</div></div>', unsafe_allow_html=True)


def apply():
    """Pasang CSS tambahan lalu ganti header, section, note, dan style_fig pada modul ui."""
    st.markdown(EXTRA_CSS, unsafe_allow_html=True)
    ui.header, ui.section, ui.note = header, section, note
    if not getattr(ui.style_fig, "_plus", False):
        base = ui.style_fig

        def style_fig(fig, *args, **kwargs):
            fig = base(fig, *args, **kwargs)
            fig.update_layout(hoverlabel=dict(bgcolor="#1F2933", font_color="#FFFFFF", font_size=12, bordercolor="#1F2933"))
            try:
                fig.update_traces(marker_cornerradius=6, selector=dict(type="bar"))
            except Exception:  # noqa: BLE001 - Plotly lama: abaikan
                pass
            return fig

        style_fig._plus = True
        ui.style_fig = style_fig