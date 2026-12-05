"""Streamlit entry point for the local historical research dashboard."""

from pathlib import Path

import streamlit as st

from tracker import view
from tracker.research import compute
from tracker.store import Store


st.set_page_config(page_title="创业板 × 红利低波研究台", layout="wide", initial_sidebar_state="expanded")
st.html(f"<style>{Path(__file__).with_name('tracker').joinpath('theme.css').read_text(encoding='utf-8')}</style>")


@st.cache_data(show_spinner=False, max_entries=3)
def load_research(snapshot):
    return compute(snapshot)


def main():
    store = Store()
    try:
        snapshot = store.active()
        previous_logs = store.logs()
    except (ValueError, OSError, KeyError) as error:
        st.error(f"本地数据快照无法读取 · {error}")
        return
    with st.sidebar:
        st.title("轮动研究台")
        st.caption("创业板 × 红利低波 · 历史模拟")
        page = st.radio("页面", list(view.PAGES), label_visibility="collapsed", key="page")
        st.divider()
        st.markdown(f"**行情截至 {snapshot.end_date}**")
        st.caption(view.timestamp_text(snapshot.updated_at))
        if previous_logs and previous_logs[0]["status"] == "error":
            st.warning("最近一次更新失败。当前显示上次有效快照。")

    try:
        result = load_research(snapshot)
    except (ValueError, OSError, KeyError) as error:
        st.error(f"无法计算已选择快照 · {error}")
        return
    view.PAGES[page](result, snapshot, previous_logs)


if __name__ == "__main__":
    main()
