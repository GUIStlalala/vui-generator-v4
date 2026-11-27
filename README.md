# V4.1 云端适配版

目标：Streamlit Community Cloud + Neon PostgreSQL；本地SQLite仍可使用。vendor中的V3.1引擎、匹配和句式组合算法未改动。

## 配置
VUI_STORAGE默认auto：有DATABASE_URL时选PostgreSQL；本地无URL时用SQLite；VUI_ENV=production却无URL时拒绝启动，不回退到临时数据库。
可显式选择postgresql或sqlite。配置按“环境变量 > Streamlit Secrets顶层 > Secrets的[vui]段”读取。空环境变量也会覆盖Secrets。
云端用PostgreSQL，无需Render磁盘变量。本地SQLite路径为data/vui.sqlite3或VUI_DB_PATH。显式生产SQLite仍需使用可靠持久目录并确认VUI_PERSISTENT_STORAGE_CONFIRMED=yes，这是保留旧版本地部署保护，不是Neon的要求。

## 本地运行
Python 3.12，安装 requirements.txt，然后设置 VUI_STORAGE=sqlite、VUI_ACCESS_CODE为自己的至少12位访问码，运行：
python -m streamlit run app.py
也可以在本地.streamlit/secrets.toml配置；该文件不得提交。示例在secrets.example.toml，不能把示例占位值直接用于上线。

## 保留与新增
保留模板、状态、历史、功能配置和登录限流。V4原先仅有登录限流记录；V4.1另加access_events访问记录，只记录时间与success/failed/blocked，不含密码、IP或数据库URL。暂不自动清理，请维护者按使用量维护。
PG使用事务级advisory lock串行写入，另保留原版本校验。兼容Neon事务池，不使用session锁，关闭自动prepared statements。每次操作独立建连并关闭。
SQLite 4.0 schema升级到4.1时只补访问表和版本；PG首次建表和种子写入在事务内完成，后续启动不覆盖用户模板。
PG功能列表按ID排序，SQLite保持原插入顺序；生成结果不受此展示排序影响。

## 迁移与备份
先停旧服务并备份。在SQLite备份副本上执行（读取时会为旧库补4.1表）：
python migrate.py --from-sqlite /备份副本/vui.sqlite3
目标用DATABASE_URL配置，须为未使用的新库。模板ID、状态、历史、功能、限流、访问记录整体迁移；目标原子写入，重复迁移或非空目标拒绝覆盖。迁移要在新站首次登录前完成。
旧JSON迁移保留：python migrate.py --from-v31 /V3.1目录
本地备份保留：python migrate.py --database /本地路径/db.sqlite3 --backup /备份路径/db.sqlite3
PG备份使用Neon工具或pg_dump，不适用SQLite备份API。真实内部数据不得迁入外部体验库。

## 测试
python -B -m unittest discover -s tests -v
无测试数据库凭证时，真实Neon测试明确skip。
在本地环境设置专用测试分支的直连VUI_TEST_DATABASE_URL及VUI_TEST_ALLOW_WRITES=yes，再运行。套件在随机vui_test_ schema内写入并删除，需CREATE SCHEMA权限；请勿使用正式数据库。测试URL用直连，避免事务池的启动search_path参数限制。
套件覆盖真实连接、种子幂等、生成一致、跨进程持久化、双连接并发、Excel事务与迁移，但不等同Streamlit平台重启验收。
72条原始资料及逻辑保留在原程序及本机私有回归包，不随云端源码包上传。

部署请依次阅读 Neon初始化说明.md、GitHub上传说明.md、Streamlit部署说明.md。测试状态见测试报告.md。
