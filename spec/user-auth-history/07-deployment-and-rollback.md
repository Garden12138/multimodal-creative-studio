# 07 — 104 部署与回滚

## 当前部署边界
- Studio `192.168.10.104:8088`
- Inference API `127.0.0.1:8090`
- Video ComfyUI `127.0.0.1:8189`
- Image ComfyUI `127.0.0.1:8190`
- Studio Conda 环境 `h3-video-studio`
- `scripts/start.sh` 单 worker，只管理 Studio 8088。

只部署 Studio。不要停止/重启 8090、8189、8190。不要恢复 8089。

## 新环境变量
```dotenv
STUDIO_REGISTRATION_ENABLED=true
STUDIO_USER_DB_PATH=/home/bj-ai/ai-services/multimodal-creative-studio/data/studio-users.sqlite3
STUDIO_SESSION_TTL_SECONDS=604800
STUDIO_COOKIE_SECURE=false
```
当前 HTTP 内网必须 false；HTTPS 部署时设 true。只增量更新 `.env`，不要覆盖原有 Inference API 配置和密钥。

## 依赖
若增加 `argon2-cffi`，在现有 Conda 环境安装：
```bash
conda activate h3-video-studio
python -m pip install "argon2-cffi>=23.1.0,<26" -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m pip check
```
不要安装/升级 torch、CUDA、ComfyUI 依赖。

## 备份
备份部署前 Git SHA、branch、工作区状态、`.env`（权限 600）、项目目录和日志。首次部署时新 DB 可能不存在。SQLite 备份要考虑 WAL 文件。员工旧历史需通过浏览器显式导入，不能清空 localStorage。

## 启动验收
```bash
cd ~/ai-services/multimodal-creative-studio
conda activate h3-video-studio
python -m pip check
python -m unittest discover -s tests -t .
python -m compileall -q studio app.py tests scripts
node --check studio/history_store.js
./scripts/start.sh --dry-run
./scripts/start.sh
curl -fsS --noproxy '*' http://127.0.0.1:8088/api/health
```

## 回滚
- 记录部署前 SHA。
- 如需回滚，只回滚 Studio 代码并重启 8088。
- 不删除 `studio-users.sqlite3`；保留数据库备份。
- 不清理 data、outputs、Inference API 文件或 ComfyUI 文件。
- 不停止/重启 8090、8189、8190。
- 旧页面可能重新读取 localStorage；不要清空旧历史键。
- 若已有新用户和历史，回滚前备份新 SQLite 数据库。

Cursor 只写代码与文档，不 SSH 104、不改服务器 `.env`、不安装依赖、不启停服务、不跑真实 GPU 任务。
