"""Halaman Promo: apakah promo menaikkan omzet harian."""
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, filters, ui


def render():
    ui.header("Promo", "Apakah promo menaikkan penjualan harian.")
    daily = data.sales_daily()
    start, end = filters.period_bar(daily)
    st.markdown(f'<p class="page-scope">{ui.tgl(start)} sampai {ui.tgl(end)}</p>', unsafe_allow_html=True)
    d = daily[(daily.sale_date >= start) & (daily.sale_date <= end)]
    pr, npr = d[d.promo_active], d[~d.promo_active]
    ui.section("Omzet pada hari promo dan tanpa promo", f"{ui.tgl(start)} sampai {ui.tgl(end)}")
    if pr.empty or npr.empty:
        st.info("Periode ini tidak memuat keduanya: hari promo dan hari tanpa promo. Pilih periode yang lebih panjang.")
    else:
        a, b = pr.revenue_idr.mean(), npr.revenue_idr.mean()
        ui.headline(f"Rata-rata omzet hari promo <b>{ui.num(a / b, 2)} kali</b> omzet hari tanpa promo.")
        ui.kgrid([
            dict(label="Selisih", value=f"{ui.num(a / b, 2)}x", sub="omzet hari promo dibanding hari tanpa promo",
                 dark=True, icon="compare_arrows"),
            dict(label="Omzet hari promo", value=ui.rp(a), sub=f"per hari, dari {ui.num(len(pr))} hari", icon="sell"),
            dict(label="Omzet hari tanpa promo", value=ui.rp(b), sub=f"per hari, dari {ui.num(len(npr))} hari", icon="payments"),
        ], cols=3)

        fig = go.Figure()
        fig.add_scatter(x=d.sale_date, y=d.revenue_idr / 1e9, mode="lines", name="Omzet harian",
                        line=dict(color="#C9CED4", width=1.6),
                        hovertemplate="%{x|%d/%m/%Y}: Rp%{y:,.2f} miliar<extra></extra>")
        fig.add_scatter(x=pr.sale_date, y=pr.revenue_idr / 1e9, mode="markers", name="Hari promo",
                        marker=dict(color=ui.TERRA, size=6),
                        hovertemplate="%{x|%d/%m/%Y}: Rp%{y:,.2f} miliar<extra>Hari promo</extra>")
        fig.update_yaxes(title_text="Miliar Rp")
        fig.update_xaxes(tickformat="%d/%m/%y")
        ui.show(ui.style_fig(fig, 340, hover="closest"))
        st.caption("Titik terakota menandai hari promo; garis abu-abu adalah omzet harian seluruh hari.")
        st.caption("Ini perbandingan dua kelompok hari, bukan bukti sebab-akibat: musim, hari libur, dan akhir pekan ikut berpengaruh.")

    pe = data.promo_effect()
    ui.section("Perubahan omzet harian saat promo menurut subkategori", "Seluruh periode")
    if pe.empty:
        st.info("Data perbandingan promo belum tersedia. Jalankan `python -m src.mart` terlebih dahulu.")
        return
    sub = pe.pivot(index=["category", "sub_category"], columns="promo", values=["avg_daily_revenue_idr", "days"])
    sub.columns = [f"{a}_{'promo' if bb else 'non'}" for a, bb in sub.columns]
    sub = sub.dropna().reset_index()
    if not {"days_promo", "days_non"} <= set(sub.columns):
        st.info("Belum ada subkategori yang punya data hari promo dan hari tanpa promo sekaligus.")
        return
    sub = sub[(sub.days_promo >= 15) & (sub.days_non >= 15)].copy()
    if sub.empty:
        st.info("Belum ada subkategori dengan minimal 15 hari promo dan 15 hari tanpa promo.")
        return
    sub["uplift"] = (sub.avg_daily_revenue_idr_promo / sub.avg_daily_revenue_idr_non - 1) * 100
    sub["label"] = sub.category + " - " + sub.sub_category
    sub = sub.sort_values("uplift", ascending=False)
    semua = st.toggle(f"Lihat semua subkategori ({len(sub)})", value=False, key="tog_all_promo")
    show = (sub if semua else sub.head(5)).sort_values("uplift")
    fig = go.Figure(go.Bar(
        x=show.uplift, y=show.label, orientation="h", marker_color=[ui.TERRA if v >= 0 else ui.GREY for v in show.uplift],
        text=[("+" if v >= 0 else "") + ui.pct(v) for v in show.uplift], textposition="outside", cliponaxis=False,
        hovertemplate="%{y}<extra></extra>"))
    lo, hi = min(0, show.uplift.min()), max(0, show.uplift.max())
    fig.update_xaxes(visible=False, range=[lo * 1.4 if lo < 0 else 0, hi * 1.3])
    fig.add_vline(x=10, line_dash="dot", line_color=ui.SLATE, annotation_text="ambang 10%", annotation_position="bottom right")
    ui.show(ui.style_fig(fig, max(260, 44 * len(show) + 40), legend=False, hover="closest"))
    flat = sub[sub.uplift < 10]
    ui.note(f"Dari {len(sub)} subkategori, <b>{len(flat)}</b> naik kurang dari 10% saat promo atau justru turun. "
            "Diskon pada subkategori ini layak ditinjau ulang.", "warn", "Temuan")