"""Halaman Pemasok: biaya produksi antar-pabrik."""
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, ui

TANPA_KATEGORI = {"scarf", "hat", "baseball cap", "tote bag", "socks"}
def render():
    ui.header("Pemasok", "Pabrik mana yang menawarkan biaya produksi terendah.")
    sp = data.supplier_comparison()
    ui.section("Biaya pemasok", "Berdasarkan katalog pemasok")
    if sp.empty:
        st.info("Data biaya pemasok belum tersedia.")
        return
    # tiap produk pemasok dipasangkan ke satu subkategori katalog toko yang paling cocok (kecocokan tinggi didahulukan)
    sp = sp.assign(_urut=(sp.match_confidence != "high").astype(int))
    terbaik = (sp.sort_values(["vendor_product_id", "_urut", "category", "sub_category"])
                 .drop_duplicates("vendor_product_id")[["vendor_product_id", "category", "sub_category"]])
    sp = sp.merge(terbaik, on=["vendor_product_id", "category", "sub_category"]).drop(columns="_urut")
    st.caption(f"Yang dibandingkan adalah {ui.num(sp.vendor_product_id.nunique())} produk pemasok. "
               "Tiap produk dipasangkan dengan satu subkategori katalog toko yang paling cocok.")
    win = (sp.groupby("factory_id").is_cheapest.mean().sort_values(ascending=False) * 100)
    ui.headline(f"Pabrik <b>{win.index[0]}</b> menawarkan biaya terendah pada <b>{ui.pct(win.iloc[0])}</b> produk yang dibandingkan.")
    ui.kgrid([dict(label="Pabrik dibandingkan", value=ui.num(sp.factory_id.nunique()), sub="pabrik pemasok", dark=True, icon="factory"),
              dict(label="Produk dibandingkan", value=ui.num(sp.vendor_product_id.nunique()), sub="produk pemasok", icon="checkroom"),
              dict(label="Paling sering termurah", value=str(win.index[0]), sub=f"{ui.pct(win.iloc[0])} dari produk", icon="workspace_premium")],
             cols=3)

    st.markdown("**Porsi produk dengan biaya terendah, menurut pabrik**")
    tab_g, tab_t = st.tabs(["Grafik", "Tabel"])
    with tab_g:
        w = win.sort_values()
        fig = go.Figure(go.Bar(x=w.values, y=w.index.astype(str), orientation="h",
                               marker_color=[ui.TERRA if f == win.index[0] else ui.SLATE for f in w.index],
                               text=[ui.pct(v) for v in w.values], textposition="outside", cliponaxis=False,
                               hovertemplate="Pabrik %{y}<extra></extra>"))
        fig.update_xaxes(visible=False, range=[0, w.max() * 1.25])
        ui.show(ui.style_fig(fig, max(240, 40 * len(w) + 60), legend=False, hover="closest"))
    with tab_t:
        pb = sp.groupby("factory_id").agg(produk=("vendor_product_id", "nunique"), termurah=("is_cheapest", "sum"),
                                          rata=("cost_idr", "mean")).reindex(win.index)
        ui.table(["Pabrik", "Produk yang ditawarkan", "Produk dengan biaya terendah", "Porsi", "Rata-rata biaya per unit"],
                 [[f, ui.num(r.produk), ui.num(r.termurah), ui.pct(win[f]), f"Rp{ui.num(r.rata)}"] for f, r in pb.iterrows()],
                 numeric=(1, 2, 3, 4))
        st.caption("Porsi = produk dengan biaya terendah dibagi seluruh produk yang dibandingkan. "
                   "Bila dua pabrik sama murah pada satu produk, keduanya dihitung.")

    grp = ["vendor_product_id", "product_name", "category", "sub_category"]
    item = sp.groupby(grp).cost_idr.agg(["min", "mean", "max", "count"]).reset_index()
    item = item[item["count"] >= 2]
    if item.empty:
        return
    # pabrik termurah dan termahal per produk
    ix = sp.loc[sp.groupby("vendor_product_id").cost_idr.idxmin()].set_index("vendor_product_id").factory_id
    ax = sp.loc[sp.groupby("vendor_product_id").cost_idr.idxmax()].set_index("vendor_product_id").factory_id
    item["termurah"], item["termahal"] = item.vendor_product_id.map(ix), item.vendor_product_id.map(ax)
    item["selisih"] = item["max"] - item["min"]
    hemat = (1 - item["min"].sum() / item["mean"].sum()) * 100
    top = item.sort_values("selisih", ascending=False).iloc[0]
    ui.kgrid([dict(label="Potensi hemat", value=ui.pct(hemat), sub="bila selalu memilih pabrik termurah", dark=True, icon="trending_down"),
              dict(label="Selisih biaya terbesar", value=f"Rp{ui.num(top.selisih)}",
                   sub=f"{top.product_name}: pabrik {top.termurah} dibanding {top.termahal}", icon="compare_arrows")], cols=2)
    ui.note(f"Bila selalu memilih pabrik termurah, biaya produksi turun sekitar <b>{ui.pct(hemat)}</b> dari rata-rata harga antar-pabrik. "
            "Kualitas, waktu kirim, dan kapasitas pabrik tidak ada di data ini dan perlu dipertimbangkan sendiri.", "info", "Potensi hemat")

    ui.section("Produk dengan selisih biaya terbesar antar-pabrik", "Berdasarkan katalog pemasok")
    urut = item.sort_values("selisih", ascending=False)
    semua = st.toggle(f"Tampilkan semua produk ({ui.num(len(urut))})", value=False, key="tog_all_gap")
    gap = urut if semua else urut.head(10)
    tab_t, tab_g = st.tabs(["Tabel", "Grafik rentang biaya"])
    with tab_t:
        tampil = gap.head(1000)
        ui.table(["No", "ID produk", "Nama produk", "Kategori", "Subkategori", "Pabrik termurah", "Biaya terendah", "Pabrik termahal", "Biaya tertinggi", "Selisih"],
         [[i, r.vendor_product_id, r.product_name,
           "-" if str(r.product_name).strip().lower() in TANPA_KATEGORI else r.category,
           r.sub_category, r.termurah, f"Rp{ui.num(r.min)}", r.termahal,
           f"Rp{ui.num(r.max)}", f"Rp{ui.num(r.selisih)}"] for i, r in enumerate(tampil.itertuples(), 1)],
         numeric=(0, 6, 8, 9), height=460 if semua else None)
        if len(gap) > len(tampil):
            st.caption(f"Menampilkan {ui.num(len(tampil))} produk teratas dari {ui.num(len(gap))}.")
    with tab_g:
        pd_ = gap.head(30).iloc[::-1]
        lab = [f"{r.vendor_product_id} {r.product_name}" for r in pd_.itertuples()]
        fig = go.Figure()
        for lo, hi, y in zip(pd_["min"], pd_["max"], lab):
            fig.add_scatter(x=[lo / 1e3, hi / 1e3], y=[y, y], mode="lines", line=dict(color="#C9C2B6", width=3), hoverinfo="skip", showlegend=False)
        fig.add_scatter(x=pd_["min"] / 1e3, y=lab, mode="markers", name="Biaya terendah", marker=dict(color=ui.TEAL, size=11),
                        hovertemplate="%{y}<br>Terendah: Rp%{x:.0f} ribu<extra></extra>")
        fig.add_scatter(x=pd_["max"] / 1e3, y=lab, mode="markers+text", name="Biaya tertinggi", marker=dict(color=ui.TERRA, size=11),
                        text=[f"selisih Rp{ui.num(v)}" for v in pd_.selisih], textposition="middle right", cliponaxis=False,
                        hovertemplate="%{y}<br>Tertinggi: Rp%{x:.0f} ribu<extra></extra>")
        fig.update_xaxes(title_text="Biaya per unit (ribu Rp)", tickformat=".0f", range=[0, pd_["max"].max() / 1e3 * 1.35], showgrid=True, gridcolor="#ECE7DF")
        fig.update_yaxes(type="category", showgrid=False)
        ui.show(ui.style_fig(fig, max(300, 34 * len(pd_) + 90), hover="closest"))
        st.caption("Titik hijau kebiruan: biaya terendah. Titik terakota: biaya tertinggi. Garis di antaranya adalah rentang biaya antar-pabrik."
                   + (f" Grafik dibatasi 30 produk teratas dari {ui.num(len(gap))}; tabel memuat semuanya." if len(gap) > 30 else ""))