"""环境变量优先；也支持Streamlit Secrets顶层键或[vui]段。"""
import os

def setting(key,default=''):
    if key in os.environ:return os.environ[key]
    import streamlit as st
    try:
        if key in st.secrets:return str(st.secrets[key])
        return str(st.secrets.get('vui',{}).get(key,default))
    except FileNotFoundError:return default

def create_store():
    mode=setting('VUI_STORAGE','auto').lower()
    if mode not in ('auto','sqlite','postgresql'):raise ValueError('VUI_STORAGE仅支持auto/sqlite/postgresql')
    if mode=='sqlite':
        from storage import SQLiteStore
        return SQLiteStore()
    url=setting('DATABASE_URL')
    if mode=='postgresql' or (mode=='auto' and url):
        if not url:raise ValueError('PostgreSQL模式需要DATABASE_URL')
        from postgres_store import PostgreSQLStore
        return PostgreSQLStore(url)
    if mode=='auto' and setting('VUI_ENV')=='production':
        raise ValueError('云端生产环境请配置Neon DATABASE_URL；未回退到临时SQLite')
    from storage import SQLiteStore
    return SQLiteStore()
