# GitHub上传
1. 解压最终V4.1包，进入v4_1_web，将里面全部发布文件上传GitHub私有仓库。仓库首页直接出现app.py、requirements.txt、vendor、样表、tests、.streamlit等。若保留外层目录，入口路径相应设为v4_1_web/app.py。
2. 更新旧V4仓库时保留版本历史，移除旧render.yaml等Render配置，避免误创建付费资源。原V4及V3.1备份保持独立。
3. 只提交secrets.example.toml占位示例，真实.streamlit/secrets.toml、.env、数据库URL和访问码不得提交。
4. 不上传SQLite数据库、备份、preview.sqlite3、原V3.1 ZIP、legacy_v21或72条私有语义单。最终发布ZIP已排除这些内容。
5. requirements.txt包含psycopg[binary]。代码提交后在Streamlit重启并验证。
6. 真实密码如误提交，先在Neon轮换密码、更新Secrets；只删当前文件不能清除Git历史中的密码。
