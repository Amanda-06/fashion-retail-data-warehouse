"""Halaman Kurs: nilai mata uang transaksi terhadap rupiah, dan pengaruhnya pada penjualan."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, filters, ui

CUR = {"USD": ("usd", ui.TERRA), "EUR": ("eur", ui.SLATE), "CNY": ("cny", ui.TEAL), "GBP": ("gbp", ui.GOLD)}


def render():
    ui.header("Kurs mata uang", "Bagaimana kurs memengaruhi nilai penjualan dalam rupiah.")
    daily = data.sales_daily()
    start, end = filters.period_bar(daily)
    d = daily[(daily.sale_date >= start) & (daily.sale_date <= end)]
    ui.section("Kurs mata uang", f"{ui.tgl(start)} sampai {ui.tgl(end)}",
               "Transaksi tercatat dalam beberapa mata uang. Kurs harian dipakai untuk menyeragamkannya ke rupiah.")
    pilih = st.multiselect("Mata uang", list(CUR), default=["USD"], key="cur_pick")
    if not pilih:
        st.info("Pilih minimal satu mata uang.")
        return
    fx = d.set_index("sale_date")[[f"fx_{CUR[c][0]}_idr" for c in pilih]].dropna(how="all")
    if fx.empty:
        st.info("Data kurs belum tersedia pada periode yang dipilih.")
        return
    fig = go.Figure()
    if len(pilih) == 1:
        c = pilih[0]
        s = fx[f"fx_{CUR[c][0]}_idr"]
        fig.add_scatter(x=s.index, y=s, mode="lines", line=dict(color=CUR[c][1], width=2.2), name=c,
                        hovertemplate="%{x|%d %b %Y}: Rp%{y:,.0f}<extra></extra>")
        fig.update_yaxes(title_text=f"Nilai 1 {c} dalam rupiah")
        first, last = s.dropna().iloc[0], s.dropna().iloc[-1]
        ui.headline(f"Pada {ui.tgl(s.dropna().index[-1])}, 1 {c} bernilai <b>Rp{ui.num(last)}</b>, "
                    f"{'naik' if last >= first else 'turun'} {ui.pct(abs(last / first - 1) * 100)} sejak awal periode.")
    else:
        base = fx.bfill().iloc[0]
        for c in pilih:
            col = f"fx_{CUR[c][0]}_idr"
            fig.add_scatter(x=fx.index, y=(fx[col] / base[col] - 1) * 100, mode="lines", name=c,
                            line=dict(color=CUR[c][1], width=2.2), hovertemplate="%{x|%d %b %Y}: %{y:+.1f}%<extra>" + c + "</extra>")
        fig.add_hline(y=0, line_color="#8C8C8C", line_dash="dot")
        fig.update_yaxes(title_text="Perubahan sejak awal periode (%)")
    kartu = []
    for c in pilih:
        sr = fx[f"fx_{CUR[c][0]}_idr"].dropna()
        if sr.empty:
            continue
        kartu.append(dict(label=f"1 {c}", value=f"Rp{ui.num(sr.iloc[-1])}", delta=(sr.iloc[-1] / sr.iloc[0] - 1) * 100,
                          sub="sejak awal periode", spark=sr.values, icon="currency_exchange"))
    if kartu:
        ui.kgrid(kartu, cols={1: 2, 2: 2, 3: 3}.get(len(kartu), 4))
    fig.update_xaxes(tickformat="%b %Y")
    ui.show(ui.style_fig(fig, 340, legend=len(pilih) > 1))
    st.caption("Kurs naik berarti barang yang dijual dalam mata uang itu bernilai lebih besar dalam rupiah.")

    _dampak(d, start, end)


def _dampak(d, start, end):
    """Penjualan menurut mata uang transaksi, nilainya dalam mata uang asal dan setara rupiah, serta pengaruh pergerakan kurs."""
    ui.section("Penjualan menurut mata uang transaksi", f"{ui.tgl(start)} sampai {ui.tgl(end)}",
               "Penjualan tiap mata uang dihitung kembali ke mata uang asalnya, lalu dibandingkan dengan nilainya dalam rupiah.")
    rows = []
    for code, (c, _) in CUR.items():
        rate, share = d[f"fx_{c}_idr"], d[f"share_rev_{c}"]
        ok = rate.notna() & share.notna() & (rate > 0)
        idr = (d.revenue_idr * share)[ok]
        if idr.sum() <= 0:
            continue
        asal = (idr / rate[ok])
        awal = rate[ok].iloc[0]
        rows.append({"kode": code, "asal": asal.sum(), "kurs": idr.sum() / asal.sum(), "idr": idr.sum(),
                     "dampak": (idr * (1 - awal / rate[ok])).sum(), "awal": awal})
    if not rows:
        st.info("Tidak ada penjualan dengan data kurs pada periode yang dipilih.")
        return
    t = pd.DataFrame(rows)
    t["porsi"] = t.idr / t.idr.sum() * 100
    terbesar = t.sort_values("idr", ascending=False).iloc[0]
    net = t.dampak.sum()
    ui.headline(f"Penjualan dalam <b>{terbesar.kode}</b> menyumbang <b>{ui.pct(terbesar.porsi)}</b> omzet. "
                f"Pergerakan kurs selama periode ini {'menambah' if net >= 0 else 'mengurangi'} omzet sekitar <b>{ui.rp(abs(net))}</b> "
                "dibanding bila kurs tetap seperti di awal periode.")
    ui.kgrid([dict(label=f"Pengaruh kurs {r.kode}", value=("+" if r.dampak >= 0 else "-") + ui.rp(abs(r.dampak)),
                   sub=f"{ui.pct(r.porsi)} dari omzet", icon="currency_exchange", dark=(r.kode == terbesar.kode))
              for r in t.sort_values("idr", ascending=False).itertuples()], cols=4)
    tab_t, tab_g = st.tabs(["Tabel", "Grafik pengaruh kurs"])
    with tab_t:
        urut = t.sort_values("idr", ascending=False)
        ui.table(["Mata uang", "Penjualan (mata uang asal)", "Kurs rata-rata", "Setara rupiah", "Porsi omzet", "Pengaruh kurs"],
                 [[r.kode, f"{ui.ringkas(r.asal)} {r.kode}", f"Rp{ui.num(r.kurs)}", ui.rp(r.idr), ui.pct(r.porsi),
                   ("+" if r.dampak >= 0 else "-") + ui.rp(abs(r.dampak))] for r in urut.itertuples()], numeric=(1, 2, 3, 4, 5))
        st.caption("Kurs rata-rata ditimbang menurut besar penjualan harian. Pengaruh kurs = selisih nilai rupiah dibanding bila "
                   "seluruh penjualan memakai kurs hari pertama periode. Nilai per mata uang diperkirakan dari omzet bersih (sebelum retur dipisah).")
    with tab_g:
        g = t.sort_values("dampak")
        fig = go.Figure(go.Bar(
            x=g.dampak / 1e9, y=g.kode, orientation="h", marker_color=[ui.TERRA if v >= 0 else ui.GREY for v in g.dampak],
            text=[("+" if v >= 0 else "-") + ui.rp(abs(v)) for v in g.dampak], textposition="outside", cliponaxis=False,
            hovertemplate="%{y}<extra></extra>"))
        lo, hi = min(0, g.dampak.min() / 1e9), max(0, g.dampak.max() / 1e9)
        fig.update_xaxes(visible=False, range=[lo * 1.6 if lo < 0 else 0, hi * 1.6 if hi > 0 else 1])
        st.markdown("**Pengaruh pergerakan kurs terhadap omzet, menurut mata uang**")
        ui.show(ui.style_fig(fig, max(220, 56 * len(g) + 60), legend=False, hover="closest"))
        st.caption("Batang terakota: kurs menaikkan nilai rupiah penjualan. Batang abu-abu: kurs menurunkannya.")