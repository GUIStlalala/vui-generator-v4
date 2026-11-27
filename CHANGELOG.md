# V4.1改动
- 新增config.py环境变量/Secrets统一读取及存储选择工厂。
- 新增postgres_store.py：SQL及事务适配；继承原存储业务，不改生成引擎。
- SQLite无损增加访问事件表，兼容4.0 schema；保留功能及模板版本控制。
- security.py保留登录限流并追加无敏感信息访问事件。
- 新增transfer.py及migrate.py参数，迁移模板历史、功能、限流和访问事件。
- app.py仅改版本文字和存储工厂，原生成流程不变。
- 新增Neon真实集成套件（无凭证明确skip），更新部署文档。
- 移除Render配置，保留本地Docker/SQLite路径。
