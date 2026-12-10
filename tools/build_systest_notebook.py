import nbformat as nbf
nb = nbf.v4.new_notebook(); C = []
def md(t): C.append(nbf.v4.new_markdown_cell(t.strip("\n")))
def code(t): C.append(nbf.v4.new_code_cell(t.strip("\n")))

md("""
# 06 - Pengujian Sistem (Bab 3.11)

Notebook ini menjalankan kasus uji otomatis dari `src/system_test.py` dan menyajikan hasilnya sebagai tabel pengujian untuk laporan.

| Kategori | Yang dipastikan |
|---|---|
| Fungsional pipeline | semua lapisan dan tabel terbentuk, baris tidak hilang tanpa catatan, relasi antar tabel utuh, mart cocok dengan fakta |
| Kualitas data | kunci tidak kosong, tidak ada duplikat, nilai berada di rentang wajar, karantina tercatat benar |
| Model | dua model, metrik lengkap, pembagian waktu tanpa kebocoran, lebih baik dari tebakan sederhana |
| Dashboard | keenam halaman tampil tanpa galat, akun BI hanya bisa membaca |
| Reliabilitas | retry, quality gate (tahan dan karantina), jadwal DAG, backup dan pemulihan |
| Reproducibility | berkas lingkungan, versi pustaka, seed model, skema dapat dibangun ulang dari nol |

Status: **LULUS** (harapan terpenuhi), **GAGAL** (tidak terpenuhi), **DILEWATI** (prasyarat belum ada, misalnya belum ada backup).
Uji performa dan skalabilitas ada di notebook 05.
""")
code('''
import sys, warnings
from pathlib import Path
sys.path.insert(0, str(Path.cwd().parent))
import pandas as pd
import matplotlib.pyplot as plt
from src import system_test

warnings.filterwarnings("ignore")
pd.set_option("display.width", 220); pd.set_option("display.max_colwidth", 110); pd.set_option("display.max_rows", 200)
plt.rcParams.update({"figure.dpi": 110, "axes.grid": True, "grid.alpha": 0.3, "axes.spines.top": False, "axes.spines.right": False})
FIG = Path("../docs/figures"); FIG.mkdir(parents=True, exist_ok=True)
system_test.OUT_DIR = Path("../docs/testing")

# True: jalankan semua uji sekarang. FULL=True menambah uji pemulihan backup dan pembangunan ulang skema (beberapa menit).
RUN_TESTS, FULL = True, True
R = system_test.run_all(full=FULL) if RUN_TESTS else pd.read_csv(system_test.OUT_DIR / "hasil_uji_sistem.csv")
print(R.status.value_counts().to_string())
''')
md("## 1. Ringkasan per kategori")
code('''
ring = R.groupby(["kategori", "status"]).size().unstack(fill_value=0)
for s in ("LULUS", "GAGAL", "DILEWATI"):
    if s not in ring: ring[s] = 0
ring = ring[["LULUS", "GAGAL", "DILEWATI"]]; ring["total"] = ring.sum(axis=1)
ring["persen_lulus"] = ring.LULUS / (ring.total - ring.DILEWATI).clip(lower=1) * 100
display(ring)
fig, ax = plt.subplots(figsize=(9, 3.6))
ring[["LULUS", "GAGAL", "DILEWATI"]].plot.barh(stacked=True, ax=ax, color=["#2E8B8B", "#C55A11", "#BFBFBF"])
ax.set_xlabel("Jumlah kasus uji"); ax.set_ylabel(""); ax.set_title("Hasil pengujian sistem per kategori"); ax.legend(ncol=3, loc="lower right", fontsize=8)
plt.tight_layout(); plt.savefig(FIG / "uji_sistem_ringkasan.png"); plt.show()
tot = len(R) - (R.status == "DILEWATI").sum()
print(f"{(R.status == 'LULUS').sum()} dari {tot} kasus yang dijalankan lulus ({(R.status == 'LULUS').sum() / max(tot, 1) * 100:.0f}%). Dilewati: {(R.status == 'DILEWATI').sum()}.")
''')
md("## 2. Tabel kasus uji lengkap\nSalin tabel ini ke Bab 3.11 (kolom ID, uji, harapan) dan Bab 4 (kolom aktual dan status).")
code('''
for kat, g in R.groupby("kategori", sort=False):
    print(f"\\n=== {kat} ===")
    display(g[["id", "uji", "harapan", "aktual", "status", "detik"]].style.map(
        lambda v: "background-color:#d9efe9" if v == "LULUS" else ("background-color:#f8d7c4" if v == "GAGAL" else ("background-color:#eeeeee" if v == "DILEWATI" else "")),
        subset=["status"]).hide(axis="index"))
''')
md("## 3. Yang perlu ditindaklanjuti")
code('''
bad = R[R.status == "GAGAL"]
if bad.empty:
    print("Tidak ada kasus uji yang gagal.")
else:
    print("Kasus GAGAL (periksa penyebab sebelum dicantumkan di laporan):")
    display(bad[["id", "uji", "aktual"]])
skp = R[R.status == "DILEWATI"]
if len(skp):
    print("\\nKasus DILEWATI (jalankan prasyaratnya lalu ulangi):")
    display(skp[["id", "uji", "aktual"]])
''')
nb["cells"] = C; nb.metadata["kernelspec"] = {"display_name": "Python 3", "language": "python", "name": "python3"}
nbf.write(nb, "notebooks/06_system_testing.ipynb"); print("ok", len(C))
