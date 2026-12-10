"""Shared presentation for the four Streamlit workspace pages."""
from pathlib import Path

import pandas as pd
import streamlit as st


STATUS_COLORS = {
    '已启用': ('#287D50', '#EAF6EE'),
    '通过': ('#287D50', '#EAF6EE'),
    '待审核': ('#946200', '#FFF5DF'),
    '存在问题': ('#C43D3D', '#FDECEC'),
    '草稿': ('#667085', '#F0F1F3'),
    '已停用': ('#667085', '#F0F1F3'),
}


def apply_styles():
    st.html(Path(__file__).with_name('workspace.css'))


def status_style(value):
    if value not in STATUS_COLORS:
        return ''
    text, background = STATUS_COLORS[value]
    return f'color: {text}; background-color: {background}; font-weight: 600'


def workspace_table(rows, *, status=None, widths=None, height='auto'):
    options = {name: st.column_config.Column(width=width) for name, width in (widths or {}).items()}
    data = pd.DataFrame(rows)
    if status in data.columns:
        data = data.style.map(status_style, subset=[status])
    return st.dataframe(data, hide_index=True, width='stretch', row_height=34,
                        height=height, column_config=options)


def status_label(value):
    text, background = STATUS_COLORS[value]
    st.html(f'<span class="workspace-status" style="color:{text};background:{background}">{value}</span>')
