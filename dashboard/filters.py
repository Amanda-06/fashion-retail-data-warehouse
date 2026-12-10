"""Filter periode. Dipasang di dalam halaman yang memakainya (bukan di sidebar), supaya pembaca tahu
bagian mana yang mengikuti filter dan bagian mana yang memakai seluruh periode."""
import pandas as pd
import streamlit as st

PRESETS = ["Seluruh periode", "12 bulan terakhir", "90 hari terakhir", "Pilih sendiri"]


def period_bar(daily: pd.DataFrame):
    """Kontrol periode di bagian atas halaman. Pilihan dibagi antar halaman lewat session_state."""
    lo, hi = daily.sale_date.min().normalize(), daily.sale_date.max().normalize()
    with st.container(key="filter_bar"):
        st.markdown('<p class="filter-label"><span class="ms" aria-hidden="true">tune</span>Periode analisis</p>',
                    unsafe_allow_html=True)
        choice = st.segmented_control("Periode", PRESETS, default="Seluruh periode", key="preset",
                                      label_visibility="collapsed") or "Seluruh periode"
        if choice == "Seluruh periode":
            start, end = lo, hi
        elif choice == "12 bulan terakhir":
            start, end = max(lo, hi - pd.DateOffset(years=1) + pd.Timedelta(days=1)), hi
        elif choice == "90 hari terakhir":
            start, end = max(lo, hi - pd.Timedelta(days=89)), hi
        else:
            rng = st.date_input("Tanggal", value=(lo.date(), hi.date()), min_value=lo.date(), max_value=hi.date(),
                                format="DD/MM/YYYY", key="custom_range")
            start, end = (pd.Timestamp(rng[0]), pd.Timestamp(rng[1])) if isinstance(rng, (list, tuple)) and len(rng) == 2 else (lo, hi)
    st.session_state["period"] = (start, end)
    return start, end


def get_period(daily: pd.DataFrame | None = None):
    """Periode aktif; bila belum ada kontrol yang dirender, kembali ke seluruh periode."""
    if "period" in st.session_state:
        return st.session_state["period"]
    return daily.sale_date.min().normalize(), daily.sale_date.max().normalize()