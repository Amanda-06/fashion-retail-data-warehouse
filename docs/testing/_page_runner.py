import os, sys
sys.path.insert(0, os.environ["PROJECT_ROOT"])
import importlib
import pandas as pd
import streamlit as st
from dashboard import data
daily = data.sales_daily() if hasattr(data, "sales_daily") else None
if daily is not None and len(daily):
    lo, hi = pd.to_datetime(daily.sale_date).min(), pd.to_datetime(daily.sale_date).max()
else:
    lo, hi = pd.Timestamp("2020-01-01"), pd.Timestamp("2030-01-01")
st.session_state["period"] = (lo, hi)
importlib.import_module("dashboard.views." + os.environ["DASH_VIEW"]).render()
