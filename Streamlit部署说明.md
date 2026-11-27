# Streamlit Community Cloud部署
1. 登录 https://share.streamlit.io/ 并连接GitHub，授予私有仓库访问权限，仓库不必公开。
2. 创建应用，选仓库、分支和app.py入口；如果保留外层v4_1_web目录则入口为v4_1_web/app.py。
3. Advanced settings选择Python 3.12。在Secrets粘贴.streamlit/secrets.example.toml，替换DATABASE_URL为Neon完整连接串，替换VUI_ACCESS_CODE为自己的至少12位随机码；保留postgresql、production。
4. 不设置Render磁盘或挂载确认变量。本方案持久数据位于Neon。保存并部署，平台根据requirements.txt安装。
5. 首次启动建表及种子。输入访问码，新增模拟功能/模板并启用，验证生成、停用、Excel导入和导出。连接失败不会回退到SQLite；核对Neon状态、URL、TLS与权限，不公开粘贴带密码的错误内容。
6. 重启Streamlit应用，重新登录，确认已保存模板、状态及功能仍存在；再用另一浏览器会话同时操作，确认旧编辑不能覆盖新版本。
7. 只有成功后才复制平台实际显示的HTTPS网址给体验者，访问码另行告知。当前交付没有虚构或预先验证该链接。
8. 更新GitHub代码时保持同一Neon连接。发布前备份，密钥轮换只改Secrets，不写代码。
官方：[部署及Python设置](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)、[Secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)。
平台额度、休眠、账号验证按其当前规则。本次未订购资源或执行真实云端部署。
