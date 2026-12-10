"""DAG harian Arva Atelier: extract -> transform -> load -> mart -> backup -> bersihkan staging.

Jadwal : 00:00 WIB setiap hari (cron 0 0 * * *, zona waktu Asia/Jakarta).
Alur   : start_batch -> [download_fx + 7 task extract paralel] -> extract_selesai -> ada_data_baru?
         -> transform -> load_dimensi -> load_fakta -> refresh_mart -> backup_database -> bersihkan_staging
         -> tutup_batch
Retry  : tiap task diulang maksimal 3 kali dengan jeda mulai 2 detik yang berlipat dua (batas 8 detik).
         Airflow menambahkan sedikit acak (jitter) pada jeda sehingga nilai aslinya sekitar 2, 4, dan 8 detik.
Gagal  : setiap kegagalan dicatat di ops.etl_log dan batch ditandai FAILED; bila ETL_ALERT_EMAIL diisi dan SMTP
         dikonfigurasi, email dikirim ke Data Engineer. Kegagalan quality gate (>5% baris) tidak diulang karena
         pengulangan tidak akan mengubah hasilnya.
Tanpa data baru: bila semua file sumber identik dengan yang sudah dimuat, tahap sesudah extract dilewati.
"""
from __future__ import annotations

import os
from datetime import timedelta

import pendulum
from airflow import DAG
from airflow.exceptions import AirflowFailException
from airflow.operators.empty import EmptyOperator
from airflow.operators.python import PythonOperator, ShortCircuitOperator
from airflow.utils.trigger_rule import TriggerRule

DAG_ID = "arva_atelier_daily_etl"
SOURCES = ["transactions", "customers", "products", "discounts", "vendor_products",
           "vendor_production_costs", "fx_rates"]
ALERT_EMAIL = os.getenv("ETL_ALERT_EMAIL", "")


# ------------------------------------------------------------------ fungsi task (impor di dalam fungsi agar parse DAG cepat)
def _batch_of(context):
    return context["ti"].xcom_pull(task_ids="start_batch")


def _on_failure(context):
    from src.db import finish_batch, log_etl
    b, ti = _batch_of(context), context["task_instance"]
    log_etl(b, ti.task_id, "FAILED", dag_id=DAG_ID, message=str(context.get("exception"))[:500])
    if b:
        finish_batch(b, "FAILED", f"{ti.task_id}: {str(context.get('exception'))[:300]}")


def _on_retry(context):
    from src.db import log_etl
    ti = context["task_instance"]
    log_etl(_batch_of(context), ti.task_id, "RETRY", dag_id=DAG_ID,
            message=f"percobaan {ti.try_number} gagal: {str(context.get('exception'))[:300]}")


def start_batch():
    from src.db import new_batch
    return new_batch(note="airflow harian")


def extract(source, batch_id):
    from src import ingest
    return ingest.ingest_source(source, batch_id)["rows"]


def download_fx(batch_id):
    from src import fx_api
    return fx_api.refresh(batch_id)


def ada_data_baru(batch_id):
    """True bila minimal satu file sumber berubah (tercatat di file_registry pada batch ini)."""
    from src.db import connect, log_etl
    conn = connect(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM ops.file_registry WHERE batch_id = %s", (batch_id,))
            n = cur.fetchone()[0]
    finally:
        conn.close()
    if n == 0:
        log_etl(batch_id, "ada_data_baru", "SKIPPED", dag_id=DAG_ID,
                message="semua file sumber identik dengan yang sudah dimuat: transform dan load dilewati")
    return n > 0


def transform(batch_id):
    from src import transform as t
    from src.quality import QualityHold
    try:
        t.run(batch_id)
    except QualityHold as exc:
        raise AirflowFailException(f"Quality gate menahan batch: {exc}") from exc


def load(batch_id, phase):
    from src import load as l
    from src.quality import QualityHold
    try:
        l.run(batch_id, phase=phase, allow_empty=True)
    except QualityHold as exc:
        raise AirflowFailException(f"Load dibatalkan: {exc}") from exc


def refresh_mart():
    from src import mart
    mart.run()


def backup_database(batch_id):
    from src import maintenance
    maintenance.backup(batch_id)
    maintenance.prune(batch_id)


def bersihkan_staging(batch_id):
    from src import maintenance
    maintenance.cleanup_staging(batch_id)


def tutup_batch(batch_id):
    """Tandai batch SUCCESS hanya bila tidak ada task yang gagal pada batch ini (file yang dilewati tetap berstatus FAILED)."""
    from src.db import connect, finish_batch
    conn = connect(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM ops.etl_log WHERE batch_id = %s AND status = 'FAILED'", (batch_id,))
            gagal = cur.fetchone()[0]
    finally:
        conn.close()
    if gagal == 0:
        finish_batch(batch_id, "SUCCESS")


# ------------------------------------------------------------------ DAG
default_args = {
    "owner": "data-engineer",
    "retries": 3,
    "retry_delay": timedelta(seconds=2),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(seconds=8),
    "on_failure_callback": _on_failure,
    "on_retry_callback": _on_retry,
    "email": [ALERT_EMAIL] if ALERT_EMAIL else [],
    "email_on_failure": bool(ALERT_EMAIL),
    "email_on_retry": False,
}
B = "{{ ti.xcom_pull(task_ids='start_batch') }}"

with DAG(
    dag_id=DAG_ID,
    description="ETL harian Arva Atelier: extract, transform, load, mart, backup, bersihkan staging",
    schedule="0 0 * * *",
    start_date=pendulum.datetime(2025, 3, 19, tz="Asia/Jakarta"),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=["arva-atelier", "etl", "harian"],
    doc_md=__doc__,
) as dag:
    t_start = PythonOperator(task_id="start_batch", python_callable=start_batch)
    t_fx = PythonOperator(task_id="download_fx", python_callable=download_fx, op_kwargs={"batch_id": B})

    t_extract = []
    for s in SOURCES:
        # file kurs tetap dimuat walau pembaruan dari API gagal (kurs lama yang tersimpan dipakai)
        op = PythonOperator(task_id=f"extract_{s}", python_callable=extract, op_kwargs={"source": s, "batch_id": B},
                            execution_timeout=timedelta(hours=1),
                            trigger_rule=TriggerRule.ALL_DONE if s == "fx_rates" else TriggerRule.ALL_SUCCESS)
        t_extract.append(op)

    # file yang gagal dibaca dilewati: tahap berikutnya tetap jalan dengan file yang berhasil
    t_join = EmptyOperator(task_id="extract_selesai", trigger_rule=TriggerRule.ALL_DONE)
    t_new = ShortCircuitOperator(task_id="ada_data_baru", python_callable=ada_data_baru, op_kwargs={"batch_id": B},
                                 ignore_downstream_trigger_rules=False, retries=0)
    t_transform = PythonOperator(task_id="transform", python_callable=transform, op_kwargs={"batch_id": B},
                                 execution_timeout=timedelta(hours=4))
    t_dims = PythonOperator(task_id="load_dimensi", python_callable=load,
                            op_kwargs={"batch_id": B, "phase": "dims"}, execution_timeout=timedelta(hours=1))
    t_facts = PythonOperator(task_id="load_fakta", python_callable=load,
                             op_kwargs={"batch_id": B, "phase": "facts"}, execution_timeout=timedelta(hours=2))
    t_mart = PythonOperator(task_id="refresh_mart", python_callable=refresh_mart, execution_timeout=timedelta(hours=1))
    t_backup = PythonOperator(task_id="backup_database", python_callable=backup_database,
                              op_kwargs={"batch_id": B}, execution_timeout=timedelta(hours=1))
    t_clean = PythonOperator(task_id="bersihkan_staging", python_callable=bersihkan_staging,
                             op_kwargs={"batch_id": B})
    t_close = PythonOperator(task_id="tutup_batch", python_callable=tutup_batch, op_kwargs={"batch_id": B},
                             trigger_rule=TriggerRule.NONE_FAILED, retries=0)

    t_start >> t_fx >> t_extract[-1]                      # kurs diperbarui dulu, baru file kurs dimuat
    t_start >> t_extract[:-1]
    t_extract >> t_join
    t_join >> t_new >> t_transform >> t_dims >> t_facts >> t_mart >> t_backup >> t_clean >> t_close
