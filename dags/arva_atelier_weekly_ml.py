"""DAG mingguan: latih ulang dua model prediksi omzet dan uji pemulihan backup (DR drill).

Jadwal : Minggu 03:00 WIB (setelah ETL harian dan backup Minggu dini hari selesai).
Model  : xgb_baseline dan xgb_full, hasilnya disimpan di mart.forecast_result, mart.model_metrics,
         dan mart.feature_importance (dibaca halaman Prediksi di dashboard).
DR     : restore_test memulihkan backup terbaru ke database sementara, membandingkan jumlah baris tabel utama,
         lalu menghapus database sementara itu.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow import DAG
from airflow.operators.python import PythonOperator

DAG_ID = "arva_atelier_weekly_ml"


def _log_failure(context):
    from src.db import log_etl
    log_etl(None, context["task_instance"].task_id, "FAILED", dag_id=DAG_ID,
            message=str(context.get("exception"))[:500])


def train_models():
    from src.ml import train
    train.run()


def restore_test():
    from src import maintenance
    maintenance.restore_test()


with DAG(
    dag_id=DAG_ID,
    description="Latih ulang model prediksi omzet dan uji pemulihan backup",
    schedule="0 3 * * 0",
    start_date=pendulum.datetime(2025, 3, 23, tz="Asia/Jakarta"),
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "data-engineer", "retries": 3, "retry_delay": timedelta(seconds=2),
                  "retry_exponential_backoff": True, "max_retry_delay": timedelta(seconds=8),
                  "on_failure_callback": _log_failure},
    tags=["arva-atelier", "ml", "mingguan"],
    doc_md=__doc__,
) as dag:
    PythonOperator(task_id="train_models", python_callable=train_models, execution_timeout=timedelta(hours=3))
    PythonOperator(task_id="restore_test", python_callable=restore_test, execution_timeout=timedelta(hours=1))
