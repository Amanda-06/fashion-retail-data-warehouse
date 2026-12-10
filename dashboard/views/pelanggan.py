"""Halaman Pelanggan: siapa saja yang berbelanja."""
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, ui

SEGMENTS = ["Champions", "Loyal", "Potensial", "Berisiko", "Hilang"]
SEG_NAME = {"Champions": "Pelanggan terbaik (Champions)", "Loyal": "Pelanggan setia (Loyal)", "Potensial": "Pelanggan potensial",
            "Berisiko": "Pelanggan berisiko", "Hilang": "Pelanggan hilang"}
SEG_MEAN = {"Champions": "Baru berbelanja dan sering membeli.", "Loyal": "Sering membeli, tetapi tidak yang paling baru.",
            "Potensial": "Baru berbelanja, belum sering.", "Berisiko": "Dulu sering membeli, sekarang lama tidak datang.",
            "Hilang": "Jarang membeli dan sudah lama tidak datang."}
SEG_ICON = {"Champions": "emoji_events", "Loyal": "favorite", "Potensial": "trending_up", "Berisiko": "warning", "Hilang": "person_off"}
GENDER = {"F": "Perempuan", "M": "Laki-laki", "D": "Lainnya (kode D)"}
GENDER_COLOR = {"F": ui.TERRA, "M": ui.SLATE, "D": ui.GOLD}


def render():
    ui.header("Pelanggan", "Siapa saja yang berbelanja, seberapa setia, dan dari mana.")
    rfm = data.customer_segment()
    if rfm.empty:
        st.info("Data pelanggan belum tersedia. Jalankan `python -m src.mart` terlebih dahulu.")
        return
    n_all, tot = rfm.customers.sum(), rfm.monetary_idr.sum()
    setia = rfm[rfm.segment.isin(["Champions", "Loyal"])]
    ui.section("Pelanggan toko", "Seluruh periode")
    ui.headline(f"<b>{ui.pct(setia.customers.sum() / n_all * 100)}</b> pelanggan adalah pelanggan terbaik dan setia, "
                f"dan mereka menyumbang <b>{ui.pct(setia.monetary_idr.sum() / tot * 100)}</b> dari seluruh omzet pelanggan.")
    ui.kgrid([dict(label="Pelanggan", value=ui.num(n_all), sub="pernah membeli", dark=True, icon="groups"),
              dict(label="Pelanggan terbaik dan setia", value=ui.num(setia.customers.sum()), sub="Champions dan Loyal", icon="loyalty"),
              dict(label="Belanja per pelanggan", value=ui.rp(tot / n_all), sub="rata-rata sepanjang data", icon="shopping_cart")], cols=3)

    ui.section("Segmen pelanggan", "Seluruh periode", "Pelanggan dikelompokkan menurut seberapa baru, seberapa sering, dan seberapa besar belanjanya (RFM).")
    seg = rfm.groupby("segment").agg(n=("customers", "sum"), omz=("monetary_idr", "sum")).reindex(SEGMENTS).dropna()
    seg["p_n"], seg["p_o"] = seg.n / seg.n.sum() * 100, seg.omz / seg.omz.sum() * 100
    names = [SEG_NAME[s] for s in seg.index]
    fig = go.Figure()
    fig.add_bar(y=names[::-1], x=seg.p_n[::-1], orientation="h", name="Porsi pelanggan", marker_color=ui.SLATE,
                text=[ui.pct(v) for v in seg.p_n[::-1]], textposition="outside", cliponaxis=False, hovertemplate="%{y}<extra></extra>")
    fig.add_bar(y=names[::-1], x=seg.p_o[::-1], orientation="h", name="Porsi omzet", marker_color=ui.TERRA,
                text=[ui.pct(v) for v in seg.p_o[::-1]], textposition="outside", cliponaxis=False, hovertemplate="%{y}<extra></extra>")
    fig.update_layout(barmode="group")
    fig.update_xaxes(visible=False, range=[0, max(seg.p_n.max(), seg.p_o.max()) * 1.25])
    ui.show(ui.style_fig(fig, 420, hover="closest"))
    ui.kgrid([dict(label=SEG_NAME[s], value=ui.pct(seg.p_n[s]),
                   sub=f"dari seluruh pelanggan. {SEG_MEAN[s]} Menyumbang {ui.pct(seg.p_o[s])} omzet.", icon=SEG_ICON[s])
              for s in seg.index], cols=3)

    known = rfm.dropna(subset=["age_group"])
    order = sorted(known.age_group.unique())
    ui.section("Total belanja menurut kelompok usia", "Seluruh periode")
    age = known.groupby(["age_group", "gender"], as_index=False).monetary_idr.sum()
    fig = go.Figure()
    for gcode in [g for g in GENDER if g in set(age.gender)]:
        x = age[age.gender == gcode].set_index("age_group").reindex(order).monetary_idr.fillna(0)
        fig.add_bar(x=order, y=x / 1e9, name=GENDER[gcode], marker_color=GENDER_COLOR[gcode],
                    hovertemplate="%{x}: Rp%{y:,.1f} miliar<extra>" + GENDER[gcode] + "</extra>")
    fig.update_layout(barmode="stack")
    fig.update_yaxes(title_text="Miliar Rp")
    ui.show(ui.style_fig(fig, 320))
    by = known.groupby("age_group")[["monetary_idr", "customers"]].sum().reindex(order)
    ui.section("Rata-rata belanja per pelanggan menurut usia", "Seluruh periode")
    avg = by.monetary_idr / by.customers
    fig = go.Figure(go.Bar(x=order, y=avg / 1e6, marker_color=[ui.TERRA if v == avg.max() else ui.TEAL for v in avg],
                           text=[ui.rp(v) for v in avg], textposition="outside",
                           cliponaxis=False, hovertemplate="%{x}: %{customdata:,} pelanggan<extra></extra>", customdata=by.customers))
    fig.update_yaxes(title_text="Juta Rp", range=[0, avg.max() / 1e6 * 1.2])
    ui.show(ui.style_fig(fig, 320, legend=False, hover="closest"))
    big = by.monetary_idr
    ui.note(f"Total belanja terbesar datang dari usia <b>{big.idxmax()}</b> ({ui.pct(big.max() / big.sum() * 100)}). "
            f"Belanja per pelanggan tertinggi ada pada usia <b>{avg.idxmax()}</b> ({ui.rp(avg.max())}).", "info", "Temuan")

    ui.section("Negara asal pelanggan", "Seluruh periode", "10 negara dengan total belanja terbesar.")
    ct = rfm.groupby("country").monetary_idr.sum().sort_values().tail(10)
    fig = go.Figure(go.Bar(x=ct.values / 1e9, y=ct.index, orientation="h",
                           marker_color=[ui.TERRA if v == ct.max() else ui.GOLD for v in ct.values],
                           text=[ui.rp(v) for v in ct.values], textposition="outside", cliponaxis=False, hovertemplate="%{y}<extra></extra>"))
    fig.update_xaxes(visible=False, range=[0, ct.max() / 1e9 * 1.3])
    ui.show(ui.style_fig(fig, 380, legend=False, hover="closest"))