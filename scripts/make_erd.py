"""Membuat diagram skema DWH (ERD galaksi) dari katalog database -> docs/erd_dwh.png dan .svg
Jalankan:  python scripts/make_erd.py        (butuh Graphviz: perintah `dot`)
Diagram selalu mengikuti skema database yang sebenarnya.
"""
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import config        # noqa: E402
from src.db import connect    # noqa: E402

OUT = config.PROJECT_ROOT / "docs"
SCHEMA = "dwh"
FACTS = {"fact_sales": "#F4B183", "fact_exchange_rate": "#F4B183", "fact_supplier_cost": "#F4B183"}
SHARED = {"dim_date", "dim_currency"}          # dimensi konform (dipakai lebih dari satu fakta)
SKIP_COLS = {"batch_id", "loaded_at", "created_at", "updated_at", "row_hash"}


def load_catalog():
    conn = connect(autocommit=True)
    cur = conn.cursor()
    cur.execute("""SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                   WHERE n.nspname=%s AND c.relkind IN ('r','p') AND NOT c.relispartition ORDER BY 1""", (SCHEMA,))
    tables = [r[0] for r in cur.fetchall()]
    cols = {}
    for t in tables:
        cur.execute("""SELECT a.attname, format_type(a.atttypid, a.atttypmod)
                       FROM pg_attribute a WHERE a.attrelid=%s::regclass AND a.attnum>0 AND NOT a.attisdropped
                       ORDER BY a.attnum""", (f"{SCHEMA}.{t}",))
        cols[t] = cur.fetchall()
    cur.execute("""SELECT conrelid::regclass::text, confrelid::regclass::text, a.attname, contype
                   FROM pg_constraint k JOIN pg_attribute a ON a.attrelid=k.conrelid AND a.attnum=ANY(k.conkey)
                   WHERE contype IN ('p','f') AND connamespace=%s::regnamespace""", (SCHEMA,))
    pk, fk = {}, []
    for rel, ref, col, typ in cur.fetchall():
        rel = rel.split(".")[-1]
        if typ == "p":
            pk.setdefault(rel, set()).add(col)
        else:
            fk.append((rel, ref.split(".")[-1], col))
    conn.close()
    return tables, cols, pk, fk


def short(t):
    t = t.replace("character varying", "varchar").replace("timestamp with time zone", "timestamptz")
    t = t.replace("timestamp without time zone", "timestamp").replace("double precision", "float8")
    return t.replace("integer", "int").replace("smallint", "smallint").replace("boolean", "bool")


def main():
    if not shutil.which("dot"):
        sys.exit("Graphviz belum terpasang (perintah 'dot' tidak ditemukan). Unduh di https://graphviz.org/download/")
    tables, cols, pk, fk = load_catalog()
    fkcols = {(a, c) for a, b, c in fk}
    # tabel partisi tidak ikut; fact_sales dipakai sebagai satu tabel
    lines = ['digraph DWH {', 'rankdir=LR; splines=true; nodesep=0.45; ranksep=2.2; concentrate=false; bgcolor="white";',
             'node [shape=plain, fontname="Helvetica", fontsize=10]; edge [color="#555555", arrowsize=0.7];',
             'labelloc="t"; fontsize=18; fontname="Helvetica-Bold"; '
             'label="Skema Data Warehouse Arva Atelier - Galaxy Schema (skema dwh)\\l'
             'Fakta (oranye) berbagi dimensi konform dim_date dan dim_currency. store_id dan invoice_id = degenerate dimension di fact_sales.\\l";']
    for t in tables:
        is_fact = t in FACTS
        head = FACTS.get(t, "#9DC3E6" if t.startswith("dim_") else "#C5E0B4")
        if t in SHARED:
            head = "#5B9BD5"
        kind = "FAKTA" if is_fact else ("DIMENSI KONFORM" if t in SHARED else ("BRIDGE" if t.startswith("bridge") else "DIMENSI"))
        rows = [f'<TR><TD BGCOLOR="{head}" COLSPAN="2"><B>{t}</B><BR/><FONT POINT-SIZE="8">{kind}</FONT></TD></TR>']
        for name, typ in cols[t]:
            if name in SKIP_COLS:
                continue
            tags = [x for x, ok in (("PK", name in pk.get(t, set())), ("FK", (t, name) in fkcols)) if ok]
            tag = ", ".join(tags)
            bold = ("<B>", "</B>") if tag else ("", "")
            rows.append(f'<TR><TD ALIGN="LEFT" PORT="{name}">{bold[0]}{name}{bold[1]}</TD>'
                        f'<TD ALIGN="LEFT"><FONT COLOR="#666666" POINT-SIZE="8">{short(typ)} {tag}</FONT></TD></TR>')
        lines.append(f'{t} [label=<<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" CELLPADDING="3" '
                     f'BGCOLOR="white">{"".join(rows)}</TABLE>>];')
    seen = set()
    for src, dst, col in fk:
        if src not in tables or dst not in tables or (src, dst, col) in seen:
            continue
        seen.add((src, dst, col))
        lines.append(f'{src} -> {dst} [xlabel="{col}", fontsize=8, fontcolor="#555555"];')
    # hubungan logis (tanpa FK fisik): bridge menautkan produk pemasok dengan kategori internal
    if "bridge_supplier_product_category" in tables and "dim_product" in tables:
        lines.append('bridge_supplier_product_category -> dim_product [style=dashed, xlabel="category, sub_category (logis)", fontsize=8];')
    lines.append('}')
    dot = "\n".join(lines)
    OUT.mkdir(exist_ok=True)
    (OUT / "erd_dwh.dot").write_text(dot, encoding="utf-8")
    for fmt, extra in (("png", ["-Gdpi=170"]), ("svg", [])):
        subprocess.run(["dot", f"-T{fmt}", *extra, str(OUT / "erd_dwh.dot"), "-o", str(OUT / f"erd_dwh.{fmt}")], check=True)
    print("Diagram dibuat:", OUT / "erd_dwh.png")


if __name__ == "__main__":
    main()
