"""Dashboard BI Arva Atelier (Streamlit).

Jalankan dari folder proyek:   streamlit run dashboard/app.py
Hanya membaca skema mart lewat akun bi_reader, jadi tidak pernah menghitung dari tabel fakta.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="Arva Atelier - Dashboard BI", page_icon=":material/storefront:", layout="wide",
                   initial_sidebar_state="expanded")

from dashboard import data, ui  # noqa: E402
from dashboard.views import kurs, pelanggan, pemasok, prediksi, promo, ringkasan  # noqa: E402

ui.inject_css()

try:
    daily = data.sales_daily()
except Exception as exc:  # noqa: BLE001
    st.error("Dashboard tidak dapat membaca database.")
    st.markdown("Periksa bahwa container `dwh-postgres` berjalan, `.env` berisi `DWH_*` dan `BI_DB_*`, "
                "dan `python -m src.mart` sudah dijalankan.")
    st.code(str(exc).strip().splitlines()[0] if str(exc).strip() else repr(exc))
    st.stop()
if daily.empty:
    st.warning("Data penjualan belum tersedia. Jalankan pipeline sampai tahap mart terlebih dahulu.")
    st.stop()

refreshed = data.last_refresh()
meta = f'<p class="brand-meta">Data diperbarui {refreshed:%d/%m/%Y %H:%M}</p>' if refreshed is not None else ""
st.sidebar.markdown(f'<p class="brand">Arva Atelier</p><p class="brand-sub">Dashboard penjualan fashion</p>{meta}', unsafe_allow_html=True)

nav = st.navigation([
    st.Page(ringkasan.render, title="Ringkasan", icon=":material/dashboard:", default=True),
    st.Page(promo.render, title="Promo", icon=":material/sell:", url_path="promo"),
    st.Page(pelanggan.render, title="Pelanggan", icon=":material/groups:", url_path="pelanggan"),
    st.Page(pemasok.render, title="Pemasok", icon=":material/factory:", url_path="pemasok"),
    st.Page(kurs.render, title="Kurs", icon=":material/currency_exchange:", url_path="kurs"),
    st.Page(prediksi.render, title="Prediksi Omzet", icon=":material/query_stats:", url_path="prediksi"),
])
nav.run()