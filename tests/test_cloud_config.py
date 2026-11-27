import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import os,tempfile,json,secrets,unittest
from unittest.mock import patch,MagicMock
from config import setting,create_store
from storage import SQLiteStore
from security import authenticate
from postgres_store import PGConnection,PostgreSQLStore,LOCK_ID
from transfer import transfer

class CloudConfiguration(unittest.TestCase):
    def test_secrets_top_level_nested_environment_precedence(self):
        with patch.dict(os.environ,{},clear=True),patch('streamlit.secrets',{'DATABASE_URL':'secret-url','vui':{'VUI_ACCESS_CODE':'nested'}}):
            self.assertEqual(setting('DATABASE_URL'),'secret-url');self.assertEqual(setting('VUI_ACCESS_CODE'),'nested')
            with patch.dict(os.environ,{'DATABASE_URL':'env-url'}):self.assertEqual(setting('DATABASE_URL'),'env-url')

    def test_factory_selects_postgres_from_secrets(self):
        with patch.dict(os.environ,{},clear=True),patch('streamlit.secrets',{'DATABASE_URL':'postgresql://placeholder'}),patch('postgres_store.PostgreSQLStore') as pg:
            self.assertIs(create_store(),pg.return_value);pg.assert_called_once_with('postgresql://placeholder')

    def test_factory_local_sqlite_and_production_fail_closed(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'VUI_DB_PATH':str(Path(td)/'db'),'VUI_STORAGE':'sqlite'},clear=True),patch('streamlit.secrets',{}):
            self.assertIsInstance(create_store(),SQLiteStore)
        with patch.dict(os.environ,{'VUI_ENV':'production'},clear=True),patch('streamlit.secrets',{}):
            with self.assertRaises(ValueError):create_store()

    def test_transaction_lock_and_sql_binding_protocol_mock(self):
        native=MagicMock()
        with PGConnection(native) as c:
            c.execute('BEGIN IMMEDIATE');c.execute('SELECT payload FROM templates WHERE id=?',('id',))
        native.execute.assert_any_call('SELECT pg_advisory_xact_lock(%s)',(LOCK_ID,))
        native.execute.assert_any_call('SELECT payload FROM templates WHERE id=%s',('id',))
        native.commit.assert_called_once();native.close.assert_called_once()

    def test_failed_transaction_rolls_back_protocol_mock(self):
        native=MagicMock()
        with self.assertRaises(ValueError):
            with PGConnection(native):raise ValueError('业务错误')
        native.rollback.assert_called_once();native.close.assert_called_once();native.commit.assert_not_called()

    def test_url_tls_required_and_connection_error_redacted(self):
        with self.assertRaises(ValueError):PostgreSQLStore('postgresql://u:secret@localhost/db')
        import psycopg
        with patch('psycopg.connect',side_effect=psycopg.OperationalError('private-password')):
            with self.assertRaises(ValueError) as err:PostgreSQLStore('postgresql://u:private-password@localhost/db?sslmode=require')
        self.assertNotIn('private-password',str(err.exception))

    def test_sqlite_migration_login_access_records_and_history(self):
        from engine_bridge import base,engine
        with tempfile.TemporaryDirectory() as td:
            source=SQLiteStore(Path(td)/'source');target=SQLiteStore(Path(td)/'target')
            f=base.read_json(Path(__file__).resolve().parents[1]/'vendor/演示输入_仅模拟.json')[0];source.save_feature(f)
            t=source.all()[0];source.set_status(t['id'],'已停用',t['revision'])
            code=secrets.token_urlsafe(18)
            with patch.dict(os.environ,{'VUI_ACCESS_CODE':code}):
                authenticate(code,source);authenticate('bad',source)
            counts=transfer(source,target)
            self.assertEqual(counts['access_events'],2);self.assertEqual(counts['login_attempts'],1)
            self.assertEqual(source.all(),target.all());self.assertEqual(source.features(),target.features())
            with self.assertRaises(ValueError):transfer(source,target)

    def test_existing_v40_sqlite_schema_upgrade_preserves_data(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'old';s=SQLiteStore(path)
            with s.connect() as c:c.execute("UPDATE meta SET value='4.0.0' WHERE key='schema_version'");c.execute('DROP TABLE access_events')
            self.assertEqual(len(SQLiteStore(path).all()),20)
            self.assertEqual(SQLiteStore(path).access_records(),[])
