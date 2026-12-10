"""Halaman 6 - Prediksi Omzet: seberapa tepat, perbandingan dua model, kapan memakai yang mana, dan prediksi hari berikutnya."""
import json
import re

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import data, ui

BASE, FULL = "xgb_baseline", "xgb_full"
NAMA = {BASE: "Baseline", FULL: "Model utama"}
DESK = {BASE: "kalender dan riwayat omzet", FULL: "baseline + promo, kurs, toko, dan komposisi penjualan"}
GROUPS = {"historis": "Riwayat omzet", "komposisi": "Komposisi penjualan kemarin", "kalender": "Kalender",
          "promo": "Promo", "kurs": "Kurs", "toko": "Toko"}
CURS = {"usd": "USD", "eur": "EUR", "cny": "CNY", "gbp": "GBP"}
FIXED = {"is_weekend": "Akhir pekan", "day_of_week": "Hari dalam minggu", "day_of_month": "Tanggal", "month": "Bulan",
         "quarter": "Kuartal", "week_of_year": "Minggu ke-", "promo_active": "Ada promo", "max_promo_discount": "Besar diskon promo",
         "days_into_promo": "Hari ke berapa dalam promo", "days_to_promo_end": "Sisa hari promo", "days_to_next_promo": "Hari menuju promo berikutnya",
         "orders_lag1": "Jumlah pesanan kemarin", "units_lag1": "Unit terjual kemarin", "return_share_lag1": "Porsi retur kemarin",
         "share_discounted_lag1": "Porsi item berdiskon kemarin", "avg_discount_lag1": "Rata-rata diskon kemarin",
         "share_new_customers_lag1": "Porsi pelanggan baru kemarin", "active_stores_lag1": "Jumlah toko aktif kemarin",
         "roll_std_7": "Fluktuasi omzet 7 hari terakhir"}


def friendly(f: str) -> str:
    if f in FIXED:
        return FIXED[f]
    if m := re.fullmatch(r"lag_(\d+)", f):
        return f"Omzet {m.group(1)} hari lalu"
    if m := re.fullmatch(r"roll_mean_(\d+)", f):
        return f"Rata-rata omzet {m.group(1)} hari terakhir"
    if m := re.fullmatch(r"fx_(\w+)_lag1", f):
        return f"Kurs {CURS.get(m.group(1), m.group(1).upper())} kemarin"
    if m := re.fullmatch(r"fx_(\w+)_chg7", f):
        return f"Perubahan kurs {CURS.get(m.group(1), m.group(1).upper())} 7 hari"
    if m := re.fullmatch(r"share_rev_(\w+)_lag1", f):
        return f"Porsi omzet {CURS.get(m.group(1), m.group(1).upper())} kemarin"
    if m := re.fullmatch(r"share_cat_(\w+)_lag1", f):
        return f"Porsi kategori {m.group(1).capitalize()} kemarin"
    return f


def _hp(row):
    h = row.get("hyperparameters")
    return json.loads(h) if isinstance(h, str) else (h or {})


METRICS = [  # kode, nama, kunci, format, makin kecil lebih baik
    ("MAE", "Rata-rata meleset per hari", "mae", lambda v: ui.rp(v), True),
    ("RMSE", "Meleset besar dihitung lebih berat", "rmse", lambda v: ui.rp(v), True),
    ("WAPE", "Meleset dari total omzet", "wape", ui.pct, True),
    ("sMAPE", "Selisih persen per hari (seimbang)", "smape", ui.pct, True),
    ("MAPE", "Selisih persen per hari", "mape", ui.pct, True),
    ("R²", "Naik-turun omzet yang terjelaskan", "r2", lambda v: ui.num(v, 3), False),
]


def _meaning(k, b, f, win):
    """Kalimat arti satu metrik, dengan angka perbandingan kedua model."""
    w = NAMA[win]
    if k == "mae":
        return (f"Rata-rata prediksi meleset dalam sehari. Baseline meleset {ui.rp(b.mae)}, model utama {ui.rp(f.mae)}. "
                f"Selisihnya {ui.rp(abs(b.mae - f.mae))} per hari.")
    if k == "rmse":
        return (f"Seperti MAE, tetapi meleset jauh dihitung lebih berat. Baseline {ui.rp(b.rmse)}, model utama {ui.rp(f.rmse)}. "
                f"{w} lebih jarang salah besar.")
    if k == "wape":
        return (f"Dari tiap Rp100 omzet, baseline meleset sekitar Rp{ui.num(b.wape, 1)} dan model utama sekitar Rp{ui.num(f.wape, 1)}.")
    if k == "smape":
        return (f"Selisih dalam persen yang dihitung per hari lalu dirata-ratakan, adil untuk hari ramai dan sepi. "
                f"Baseline {ui.pct(b.smape)}, model utama {ui.pct(f.smape)}.")
    if k == "mape":
        return (f"Seperti sMAPE, tetapi hari beromzet rendah berpengaruh besar. Baseline {ui.pct(b.mape)}, model utama {ui.pct(f.mape)}.")
    return (f"Porsi naik-turun omzet yang bisa dijelaskan model. 1 berarti sempurna. Baseline {ui.num(b.r2 * 100, 1)}%, "
            f"model utama {ui.num(f.r2 * 100, 1)}%.")


def _conditions(test, sales):
    """MAE tiap model pada kondisi hari tertentu, dan model mana yang lebih tepat."""
    t = test.pivot(index="forecast_date", columns="model_name", values=["actual_idr", "predicted_idr"])
    err = (t["actual_idr"] - t["predicted_idr"]).abs()[[BASE, FULL]]
    act = t["actual_idr"][FULL]
    info = sales.set_index("sale_date").reindex(err.index)
    promo = info.promo_active.fillna(False).astype(bool)
    weekend = err.index.dayofweek >= 5
    top = act >= act.quantile(0.95)
    sets = [("Hari biasa tanpa promo", ~promo & ~weekend), ("Hari promo", promo), ("Akhir pekan", pd.Series(weekend, index=err.index)),
            ("5% hari dengan omzet tertinggi", top)]
    rows = []
    for name, mask in sets:
        mask = mask.reindex(err.index).fillna(False)
        if mask.sum() < 5:
            continue
        e = err[mask]
        rows.append({"kondisi": name, "hari": int(mask.sum()), BASE: e[BASE].mean(), FULL: e[FULL].mean(),
                     "menang": FULL if e[FULL].mean() < e[BASE].mean() else BASE,
                     "hari_utama": int((e[FULL] < e[BASE]).sum())})
    return pd.DataFrame(rows), err


def render():
    ui.header("Prediksi omzet", "Seberapa tepat model menebak omzet harian, model mana yang dipakai untuk kondisi apa, dan perkiraan hari berikutnya.")
    run = data.latest_run()
    if not run:
        st.info("Belum ada hasil model. Jalankan `python -m src.ml.train` terlebih dahulu.")
        return
    met, fc, imp = data.model_tables(run)
    if BASE not in met.index or FULL not in met.index:
        st.warning("Hasil model belum lengkap untuk run terbaru.")
        return
    test = fc[fc.split == "test"]
    if test.empty:
        st.info("Belum ada hari pengujian pada run model terbaru.")
        return
    b, f = met.loc[BASE], met.loc[FULL]
    n_test = test.forecast_date.nunique()
    d0, d1 = test.forecast_date.min(), test.forecast_date.max()
    st.markdown(f'<p class="page-scope">Hari pengujian: {ui.tgl(d0)} sampai {ui.tgl(d1)} ({ui.num(n_test)} hari)</p>', unsafe_allow_html=True)

    # ---------------------------------------------------------------- temuan utama
    ui.section("Seberapa tepat prediksi omzet harian?", f"{ui.tgl(d0)} sampai {ui.tgl(d1)}")
    ui.headline(f"Pada {ui.num(n_test)} hari pengujian, prediksi model utama rata-rata meleset <b>{ui.rp(f.mae)}</b> per hari.")
    ui.kgrid([
        dict(label="Model utama: rata-rata meleset", value=ui.rp(f.mae), sub="per hari (MAE), dibanding baseline",
             delta=(f.mae / b.mae - 1) * 100, good_when_up=False, dark=True, icon="target"),
        dict(label="Baseline: rata-rata meleset", value=ui.rp(b.mae), sub="per hari (MAE)", icon="target"),
        dict(label="Meleset dari total omzet", value=ui.pct(f.wape), sub=f"model utama (WAPE); baseline {ui.pct(b.wape)}", icon="percent"),
        dict(label="Naik-turun yang terjelaskan", value=ui.num(f.r2, 3), sub=f"model utama (R²); baseline {ui.num(b.r2, 3)}", icon="functions"),
    ], cols=4)
    st.caption("Baseline memakai kalender dan riwayat omzet. Model utama menambahkan promo, kurs, toko, dan komposisi penjualan. "
               "Hari pengujian tidak pernah dilihat model saat belajar.")

    # ---------------------------------------------------------------- aktual vs prediksi
    ui.section("Omzet sebenarnya dan hasil prediksi", f"{ui.tgl(d0)} sampai {ui.tgl(d1)}")
    pilih = st.segmented_control("Tampilkan prediksi", ["Model utama", "Baseline", "Keduanya"], default="Model utama", key="pilih_model") or "Model utama"
    a = test[test.model_name == FULL].set_index("forecast_date")
    fig = go.Figure()
    fig.add_scatter(x=a.index, y=a.actual_idr / 1e9, name="Omzet sebenarnya", mode="lines", line=dict(color=ui.INK, width=2.6),
                    hovertemplate="%{x|%d %b %Y}: Rp%{y:,.2f} miliar<extra>Sebenarnya</extra>")
    for m, color, label in ((FULL, ui.TERRA, "Prediksi model utama"), (BASE, ui.SLATE, "Prediksi baseline")):
        if pilih == "Keduanya" or NAMA[m] == pilih:
            p = test[test.model_name == m].set_index("forecast_date")
            fig.add_scatter(x=p.index, y=p.predicted_idr / 1e9, name=label, mode="lines", line=dict(color=color, width=2, dash="dash"),
                            hovertemplate="%{x|%d %b %Y}: Rp%{y:,.2f} miliar<extra>" + label + "</extra>")
    fig.update_yaxes(title_text="Omzet harian (miliar Rp)")
    fig.update_xaxes(tickformat="%d %b %Y")
    ui.show(ui.style_fig(fig, 380))
    st.caption("Garis tegas adalah omzet sebenarnya, garis putus-putus adalah prediksi.")

    # ---------------------------------------------------------------- kartu metrik
    ui.section("Bandingkan hasil kedua model", f"{ui.num(n_test)} hari pengujian", "Kotak berbingkai terakota menandai model yang lebih baik pada ukuran itu.")
    wins = 0
    kalah = []
    for i in range(0, len(METRICS), 3):
        cols = st.columns(3)
        for col, (code, nama, k, fmt, low) in zip(cols, METRICS[i:i + 3]):
            utama_menang = bool((f[k] < b[k]) if low else (f[k] > b[k]))
            win = FULL if utama_menang else BASE
            wins += utama_menang
            if not utama_menang:
                kalah.append(code)
            ui.metric_card(col, nama, code, ("Baseline", fmt(b[k]), win == BASE), ("Model utama", fmt(f[k]), win == FULL),
                           f"{NAMA[win]} lebih baik.", _meaning(k, b, f, win))
        st.write("")
    kal = f"Model utama lebih baik pada <b>{wins} dari {len(METRICS)}</b> ukuran."
    if kalah:
        kal += (" Baseline masih unggul pada " + ", ".join(kalah)
                + ": pada hari omzet rendah, model utama sedikit lebih jauh meleset secara persentase.")
    if pd.notna(f.mae_seed_std) and abs(b.mae - f.mae) < float(f.mae_seed_std):
        kal += (f" Selisih MAE ({ui.rp(abs(b.mae - f.mae))}) lebih kecil dari variasi hasil antar-percobaan model utama "
                f"({ui.rp(float(f.mae_seed_std))}), jadi keunggulan pada MAE belum pasti.")
    ui.note(kal, "warn", "Hasil")

    sales = data.sales_daily()
    _model_mana(test, sales, n_test)
    _masa_depan(run, sales)


def _model_mana(test, sales, n_test):
    """Selisih ketepatan kedua model menurut jenis hari (grafik selisih dan tabel rincian)."""
    cond, err = _conditions(test, sales)
    ui.section("Pakai model yang mana?", f"{ui.num(n_test)} hari pengujian",
               "Selisih ketepatan kedua model menurut jenis hari. Garis tengah adalah 0: kedua model sama tepat.")
    if cond.empty:
        st.info("Hari pengujian terlalu sedikit untuk dibagi menurut jenis hari.")
        return
    cond = cond.assign(unggul=cond[BASE] - cond[FULL])          # positif: model utama lebih tepat
    tab_g, tab_t = st.tabs(["Grafik", "Tabel"])
    with tab_g:
        fig = go.Figure()
        for nama, mask, color in (("Model utama lebih tepat", cond.unggul >= 0, ui.TERRA), ("Baseline lebih tepat", cond.unggul < 0, ui.SLATE)):
            d = cond[mask]
            fig.add_bar(y=d.kondisi, x=d.unggul / 1e6, orientation="h", name=nama, marker_color=color,
                        text=[f"{ui.rp(abs(v))} per hari" for v in d.unggul], textposition="outside", cliponaxis=False,
                        hovertemplate="%{y}<br>" + nama + ": Rp%{customdata:,.0f} per hari<extra></extra>", customdata=d.unggul.abs())
        lim = max(abs(cond.unggul).max() / 1e6, 1) * 1.7
        fig.add_vline(x=0, line_color=ui.INK, line_width=1.5)
        fig.update_layout(barmode="overlay")
        fig.add_annotation(xref="paper", yref="paper", x=0.0, y=1.12, xanchor="left", showarrow=False, text="\u2190 Baseline lebih tepat",
                           font=dict(color=ui.SLATE, size=14))
        fig.add_annotation(xref="paper", yref="paper", x=1.0, y=1.12, xanchor="right", showarrow=False, text="Model utama lebih tepat \u2192",
                           font=dict(color=ui.TERRA_TXT, size=14))
        fig.update_xaxes(range=[-lim, lim], title_text="Selisih rata-rata meleset per hari (juta Rp)", zeroline=False, showgrid=True, gridcolor="#ECE7DF")
        fig.update_yaxes(autorange="reversed", showgrid=False)
        ui.show(ui.style_fig(fig, max(260, 70 * len(cond) + 110), legend=False, hover="closest").update_layout(margin=dict(t=48)))
    with tab_t:
        ui.table(["Jenis hari", "Jumlah hari", "Baseline meleset", "Model utama meleset", "Lebih tepat"],
                 [[r.kondisi, ui.num(r.hari), ui.rp(r[BASE]), ui.rp(r[FULL]), NAMA[r.menang]] for _, r in cond.iterrows()],
                 numeric=(1, 2, 3))
        st.caption("Angka adalah rata-rata selisih antara omzet sebenarnya dan prediksi per hari. Angka lebih kecil berarti lebih tepat.")

    uti, dasar = cond[cond.unggul >= 0].kondisi.tolist(), cond[cond.unggul < 0].kondisi.tolist()
    if not dasar:
        teks = "Model utama lebih tepat pada semua jenis hari di atas. Pakai model utama."
    elif not uti:
        teks = "Baseline lebih tepat pada semua jenis hari di atas. Pakai baseline."
    else:
        teks = (f"Pakai <b>model utama</b> untuk: {', '.join(x.lower() for x in uti)}. "
                f"Pakai <b>baseline</b> untuk: {', '.join(x.lower() for x in dasar)}.")
    n_win = int((err[FULL] < err[BASE]).sum())
    teks += f" Per hari, model utama lebih dekat ke omzet sebenarnya pada {ui.num(n_win)} dari {ui.num(len(err))} hari."
    ui.note(teks, "info", "Saran")


def _masa_depan(run, sales):
    """Prediksi beberapa hari setelah data terakhir, dari model hasil run terbaru."""
    ft = data.forecast_future(run)
    akhir = sales.sale_date.max()
    ui.section("Prediksi hari-hari berikutnya", f"setelah data terakhir, {ui.tgl(akhir)}",
               "Perkiraan omzet harian untuk hari-hari yang belum tercatat.")
    if ft.empty:
        st.info("Prediksi hari berikutnya belum dibuat. Jalankan `python -m src.ml.forecast` terlebih dahulu.")
        return
    u = ft[ft.model_name == FULL].sort_values("forecast_date")
    b = ft[ft.model_name == BASE].set_index("forecast_date")
    ui.headline(f"Model utama memperkirakan omzet <b>{ui.rp(u.predicted_idr.sum())}</b> dalam {len(u)} hari setelah {ui.tgl(akhir)} "
                f"({ui.tgl(u.forecast_date.min())} sampai {ui.tgl(u.forecast_date.max())}), rata-rata {ui.rp(u.predicted_idr.mean())} per hari.")
    pk = u.loc[u.predicted_idr.idxmax()]
    ui.kgrid([dict(label="Total prediksi", value=ui.rp(u.predicted_idr.sum()), sub=f"{len(u)} hari ke depan", dark=True, icon="query_stats"),
              dict(label="Rata-rata per hari", value=ui.rp(u.predicted_idr.mean()), sub="prediksi model utama", icon="payments"),
              dict(label="Hari tertinggi", value=ui.rp(pk.predicted_idr),
                   sub=f"{ui.HARI[pk.forecast_date.dayofweek]}, {ui.tgl(pk.forecast_date)}", icon="event")], cols=3)
    tab_g, tab_t = st.tabs(["Grafik", "Tabel"])
    with tab_g:
        tampil_b = st.toggle("Tampilkan prediksi baseline", value=False, key="tog_future_base")
        hist = sales[sales.sale_date > akhir - pd.Timedelta(days=28)].sort_values("sale_date")
        fig = go.Figure()
        fig.add_scatter(x=hist.sale_date, y=hist.revenue_idr / 1e9, name="Omzet sebenarnya", mode="lines", line=dict(color=ui.INK, width=2.6),
                        hovertemplate="%{x|%d %b %Y}: Rp%{y:,.2f} miliar<extra>Sebenarnya</extra>")
        x = list(u.forecast_date) + list(u.forecast_date[::-1])
        y = list(u.upper_idr / 1e9) + list(u.lower_idr[::-1] / 1e9)
        fig.add_scatter(x=x, y=y, mode="lines", fill="toself", fillcolor="rgba(197,90,17,0.15)", line=dict(width=0),
                        name="Rentang kesalahan lazim", hoverinfo="skip")
        sx = [hist.sale_date.iloc[-1]] + list(u.forecast_date)
        sy = [hist.revenue_idr.iloc[-1] / 1e9] + list(u.predicted_idr / 1e9)
        fig.add_scatter(x=sx, y=sy, name="Prediksi model utama", mode="lines+markers", line=dict(color=ui.TERRA, width=2, dash="dash"),
                        marker=dict(size=7), hovertemplate="%{x|%d %b %Y}: Rp%{y:,.2f} miliar<extra>Prediksi model utama</extra>")
        if tampil_b and not b.empty:
            fig.add_scatter(x=b.index, y=b.predicted_idr / 1e9, name="Prediksi baseline", mode="lines+markers",
                            line=dict(color=ui.SLATE, width=2, dash="dash"), marker=dict(size=7),
                            hovertemplate="%{x|%d %b %Y}: Rp%{y:,.2f} miliar<extra>Prediksi baseline</extra>")
        fig.update_yaxes(title_text="Omzet harian (miliar Rp)")
        fig.update_xaxes(tickformat="%d %b")
        ui.show(ui.style_fig(fig, 380))
    with tab_t:
        ui.table(["Tanggal", "Prediksi model utama", "Rentang lazim", "Baseline", "Promo"],
                 [[f"{ui.HARI[r.forecast_date.dayofweek]}, {ui.tgl(r.forecast_date)}", ui.rp(r.predicted_idr),
                   f"{ui.rp(r.lower_idr)} sampai {ui.rp(r.upper_idr)}",
                   ui.rp(b.predicted_idr.get(r.forecast_date)) if r.forecast_date in b.index else "-",
                   "Ya" if r.promo_active else "Tidak"] for r in u.itertuples()], numeric=(1, 2, 3))
    st.caption("Model dilatih untuk menebak 1 hari ke depan. Untuk hari ke-2 dan seterusnya, prediksi hari sebelumnya dipakai sebagai omzet kemarin, "
               "sedangkan kurs, jumlah toko, dan komposisi penjualan dianggap sama seperti hari data terakhir. Makin jauh harinya makin kurang pasti. "
               "Rentang dihitung dari selisih prediksi 1 hari pada hari pengujian (80% hari pengujian), sehingga untuk hari yang jauh rentang sebenarnya lebih lebar.")