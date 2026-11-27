# Neon初始化
1. 在Neon控制台创建项目、数据库及角色，先使用独立测试分支。
2. 点击Connect复制PostgreSQL连接串。应用可以使用-pooler池化URL；保留Neon提供的TLS参数，至少sslmode=require；原串如有channel_binding=require也保留。
3. 将URL保存到Streamlit Secrets的DATABASE_URL，不放入GitHub或截图。应用采用psycopg3，关闭自动预处理，使用事务级锁。
4. 首次启动自动建立meta、templates、features、login_attempts、access_events五张表和20条通用种子，schema为4.1.0。初始化幂等，不会在重启时覆盖用户模板。角色须有建表及读写权限。
5. 可先在本地配置同一URL并运行 python migrate.py 完成初始化。迁移旧SQLite见README，须使用备份副本和未使用的新目标库。
6. SQL Editor可查询 SELECT key,value FROM meta; 及 SELECT count(*) FROM templates; 新库分别应显示4.1.0、20条。
7. 实际云端测试使用独立分支的直连URL；测试会清理自己创建的随机schema。不要使用正式数据库。
参考：[Neon Python](https://neon.com/docs/guides/python)、[Neon连接池](https://neon.com/docs/connect/connection-pooling)。
本次未提供Neon凭证，真实云端连接和部署均未实测。
