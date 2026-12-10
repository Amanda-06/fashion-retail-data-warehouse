"""Halaman 1 - Ringkasan: dari angka terbesar (omzet) ke rincian (bulan, subkategori, produk)."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, filters, ui

METRIC = {"Omzet": ("revenue_idr", "omzet tertinggi"), "Unit terjual": ("units_net", "paling banyak terjual"),
          "Margin": ("margin_idr", "margin tertinggi")}


def _tot(df):
    return {"omzet": df.revenue_idr.sum(), "margin": df.margin_idr.sum(), "pesanan": df.orders.sum(), "unit": df.units_net.sum()}


def _val(col, v):
    return ui.num(v) + " unit" if col == "units_net" else ui.rp(v)


def render():
    ui.header("Ringkasan penjualan", "Berapa omzet toko, kapan naik dan turun, dan produk apa yang paling laku.")
    daily = data.sales_daily()
    start, end = filters.period_bar(daily)
    cur = daily[(daily.sale_date >= start) & (daily.sale_date <= end)]
    st.markdown(f'<p class="page-scope">{ui.tgl(start)} sampai {ui.tgl(end)}</p>', unsafe_allow_html=True)
    if cur.empty:
        st.info("Tidak ada transaksi pada periode yang dipilih. Pilih periode lain.")
        return

    n_days = (end - start).days + 1
    prev = daily[(daily.sale_date >= start - pd.Timedelta(days=n_days)) & (daily.sale_date < start)]
    comparable = len(prev) >= n_days * 0.9            # perubahan hanya ditampilkan bila periode pembanding lengkap
    t, p = _tot(cur), (_tot(prev) if comparable else None)

    def chg(k):
        return (t[k] / p[k] - 1) * 100 if p and p[k] else None

    mon = cur.set_index("sale_date")[["revenue_idr", "margin_idr", "orders", "units_net"]].resample("MS").sum()
    if t["omzet"]:
        ui.headline(f"Omzet bersih <b>{ui.rp(t['omzet'])}</b> dengan margin <b>{ui.pct(t['margin'] / t['omzet'] * 100)}</b> "
                    f"dari <b>{ui.num(t['pesanan'])}</b> pesanan.")
    ui.kgrid([
        dict(label="Omzet bersih", value=ui.rp(t["omzet"]), delta=chg("omzet"), dark=True, spark=mon.revenue_idr.values, icon="payments",
             sub="dibanding periode sebelumnya" if comparable else "tanpa periode pembanding yang sebanding"),
        dict(label="Margin (Rp)", value=ui.rp(t["margin"]), delta=chg("margin"), spark=mon.margin_idr.values, icon="savings"),
        dict(label="Margin (%)", value=ui.pct(t["margin"] / t["omzet"] * 100) if t["omzet"] else "-", sub="dari omzet bersih", icon="percent"),
        dict(label="Pesanan", value=ui.num(t["pesanan"]), delta=chg("pesanan"), spark=mon.orders.values, icon="shopping_bag"),
        dict(label="Unit terjual", value=ui.num(t["unit"]), delta=chg("unit"), spark=mon.units_net.values, icon="inventory_2"),
        dict(label="Nilai per pesanan", value=ui.rp(t["omzet"] / t["pesanan"]) if t["pesanan"] else "-", sub="rata-rata omzet tiap pesanan",
             icon="receipt_long"),
    ], cols=3)
    st.caption("Omzet bersih = penjualan dikurangi retur, dalam rupiah dengan kurs pada tanggal transaksi.")

    # ---------------------------------------------------------------- per bulan
    ui.section("Omzet bersih per bulan", f"{ui.tgl(start)} sampai {ui.tgl(end)}")
    s = cur.set_index("sale_date")[["revenue_idr", "margin_idr"]]
    m = s.resample("MS").sum()
    days = cur.set_index("sale_date").revenue_idr.resample("MS").count()
    full = days >= m.index.days_in_month
    labels = [ui.month_label(i) for i in m.index]
    show_margin = st.toggle("Tampilkan margin", value=False, key="tog_margin")
    fig = go.Figure()
    fig.add_bar(x=labels, y=m.revenue_idr / 1e9, name="Omzet bersih",
                marker_color=[ui.TERRA if f else "#E6B999" for f in full],
                hovertemplate="%{x}: Rp%{y:,.2f} miliar<extra>Omzet bersih</extra>")
    if show_margin:
        fig.add_scatter(x=labels, y=m.margin_idr / 1e9, name="Margin", mode="lines+markers",
                        line=dict(color=ui.SLATE, width=2.5), hovertemplate="%{x}: Rp%{y:,.2f} miliar<extra>Margin</extra>")
    if len(m) >= 3:
        pk = int(m.revenue_idr.values.argmax())
        fig.add_annotation(x=labels[pk], y=m.revenue_idr.iloc[pk] / 1e9, text="Tertinggi", showarrow=True, arrowhead=0, ay=-26,
                           font=dict(color=ui.TERRA_TXT, size=12), arrowcolor=ui.TERRA_TXT)
        fig.update_yaxes(range=[0, m.revenue_idr.max() / 1e9 * 1.2])
    fig.update_xaxes(type="category", tickangle=-45, automargin=True)
    fig.update_yaxes(title_text="Miliar Rp")
    ui.show(ui.style_fig(fig, 360, legend=show_margin))
    if not full.all():
        sebagian = [f"{ui.BULAN_PENUH[i.month - 1]}, sampai tanggal {cur.sale_date[cur.sale_date.dt.to_period('M') == i.to_period('M')].max().day}"
                    for i in m.index[~full.values]]
        ui.note("Batang pucat adalah bulan yang datanya belum penuh: " + "; ".join(sebagian) + ".", "info", "Catatan")

    # ---------------------------------------------------------------- subkategori
    cat = data.category_daily()
    cat = cat[(cat.sale_date >= start) & (cat.sale_date <= end)]
    pilih = st.segmented_control("Urutkan menurut", list(METRIC), default="Omzet", key="metric_top") or "Omzet"
    col, frasa = METRIC[pilih]
    g = cat.groupby(["category", "sub_category"], as_index=False)[["revenue_idr", "margin_idr", "units_net"]].sum()
    ui.section(f"Subkategori dengan {frasa}", f"{ui.tgl(start)} sampai {ui.tgl(end)}")
    if g.empty or g[col].sum() <= 0:
        st.info("Tidak ada transaksi untuk kategori ini pada periode yang dipilih.")
    else:
        g = g.sort_values(col, ascending=False)
        semua = st.toggle(f"Lihat semua subkategori ({len(g)})", value=False, key="tog_all_sub")
        top = (g if semua else g.head(5)).sort_values(col)
        top["label"] = top.category + " - " + top.sub_category
        scale = 1 if col == "units_net" else 1e9
        fig = go.Figure(go.Bar(
            x=top[col] / scale, y=top.label, orientation="h", marker_color=[ui.CAT_COLORS.get(c, ui.GREY) for c in top.category],
            text=[_val(col, v) for v in top[col]], textposition="outside", cliponaxis=False,
            hovertemplate="%{y}<extra></extra>"))
        fig.update_xaxes(visible=False, range=[0, top[col].max() / scale * 1.3])
        ui.show(ui.style_fig(fig, max(260, 46 * len(top) + 40), legend=False, hover="closest"))
        chips = " ".join(
            f'<span style="display:inline-flex;align-items:center;gap:6px;margin-right:16px;font-size:.88rem;color:#5B6670">'
            f'<span style="width:10px;height:10px;border-radius:50%;background:{c}"></span>{k}</span>'
            for k, c in ui.CAT_COLORS.items())
        st.markdown(f'<div style="margin:-4px 0 6px 0">Warna batang menunjukkan kategori: {chips}</div>', unsafe_allow_html=True)

        share = g.groupby("category")[col].sum().sort_values(ascending=False)
        ui.section("Porsi tiap kategori", f"{pilih}, {ui.tgl(start)} sampai {ui.tgl(end)}")
        fig = go.Figure()
        for k, v in share.items():
            porsi = v / share.sum() * 100
            fig.add_bar(x=[porsi], y=[""], orientation="h", name=k, marker_color=ui.CAT_COLORS.get(k, ui.GREY),
                        text=f"{k}<br>{ui.pct(porsi)}", textposition="inside", insidetextanchor="middle",
                        textfont=dict(color="#FFFFFF", size=18, family="Inter, Segoe UI, sans-serif"),
                        hovertemplate=f"{k}: {ui.pct(porsi)}<extra></extra>")
        fig.update_layout(barmode="stack")
        fig.update_xaxes(visible=False, range=[0, 100])
        fig.update_yaxes(visible=False)
        ui.show(ui.style_fig(fig, 150, legend=False, hover="closest"))

    # ---------------------------------------------------------------- produk
    ui.section("Produk dengan omzet tertinggi", "Seluruh periode")
    prod = data.product_performance()
    if prod.empty:
        st.info("Peringkat produk belum tersedia. Jalankan `python -m src.mart` terlebih dahulu.")
        return
    kats = sorted(prod.category.dropna().unique())
    kat = st.multiselect("Kategori", kats, default=kats, key="kat_prod")
    urut = prod[prod.category.isin(kat)].sort_values("revenue_idr", ascending=False)
    if urut.empty:
        st.info("Tidak ada produk untuk kategori yang dipilih.")
        return
    semua = st.toggle(f"Tampilkan peringkat semua produk ({ui.num(len(urut))})", value=False, key="tog_all_prod")
    tab = (urut if semua else urut.head(10)).copy()
    tab.insert(0, "no", range(1, len(tab) + 1))
    tab["omzet_miliar"] = tab.revenue_idr / 1e9
    tab["margin_pct"] = tab.margin_idr / tab.revenue_idr * 100
    st.dataframe(
        tab[["no", "description_en", "omzet_miliar", "units_net", "category", "sub_category", "margin_pct"]],
        hide_index=True, width="stretch", height=(420 if semua else "auto"),
        column_config={
            "no": st.column_config.NumberColumn("No", format="%d", width="small"),
            "description_en": st.column_config.TextColumn("Produk", width="large"),
            "omzet_miliar": st.column_config.ProgressColumn("Omzet (miliar Rp)", format="%.2f", min_value=0,
                                                            max_value=float(max(tab.omzet_miliar.max(), 0.01))),
            "units_net": st.column_config.NumberColumn("Unit", format="%d"),
            "category": "Kategori", "sub_category": "Subkategori",
            "margin_pct": st.column_config.NumberColumn("Margin (%)", format="%.1f"),
        })
    st.caption("Ukuran dan warna produk tidak ditampilkan; rincian berhenti pada kategori dan subkategori.")