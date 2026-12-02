# 02 — 用户历史隔离与数据模型

## 现状
V3 历史在浏览器 localStorage；Studio 没有服务端历史 DB。Inference API 独立管理真实推理任务和生成结果。

## 新数据库
默认 `data/studio-users.sqlite3`，由 `STUDIO_USER_DB_PATH` 覆盖。使用标准库 sqlite3，启用 foreign_keys、WAL、busy_timeout、版本化 schema migration 和必要索引。

该库只保存用户、Session 和 Studio 历史关联，不保存媒体文件，也不是 Inference API 任务数据库。

## 建议表
### users
`id, username (UNIQUE NOCASE), display_name, password_hash, created_at, disabled_at`

### sessions
`id, user_id, token_hash, csrf_token_hash, created_at, expires_at, last_seen_at, revoked_at`

### studio_task_history
`id, user_id, task_id, media_type, mode, prompt, params_json, created_at, source`
唯一约束 `(user_id, media_type, task_id)`。

### legacy_history_imports
`browser_id UNIQUE, user_id, imported_at, imported_count`，避免同一浏览器历史被多个账号重复认领。

索引建议：
- `(user_id, media_type, created_at DESC)`
- `(user_id, task_id)`
- `sessions(token_hash, expires_at)`

## 任务归属
生成路由从 Session 取得 user_id，调用现有 InferenceClient。上游返回 task_id 后保存归属。前端传来的 user_id 不可信。

任务查询和文件读取必须先检查 `(user_id, media_type, task_id)`。非本人或已删除记录统一 404。

如果上游任务已创建但 Studio DB 写入失败：不删除上游任务、不自动重新提交；记录 task_id（不记录密钥），返回明确错误说明任务可能已提交但 Studio 历史保存失败。

## 历史读取
`GET /api/history?media_type=image&limit=30&offset=0` 只返回当前用户记录。默认每工作区 30 条，最大 100 条，支持分页。DB 不限制只保留 30 条。

## 删除语义（强制）
单条：
```sql
DELETE FROM studio_task_history
WHERE user_id = ? AND media_type = ? AND task_id = ?;
```
清空一个工作区：
```sql
DELETE FROM studio_task_history
WHERE user_id = ? AND media_type = ?;
```
清空全部：
```sql
DELETE FROM studio_task_history WHERE user_id = ?;
```

删除只影响 Studio 的历史关联行。禁止调用 Inference API DELETE、ComfyUI history/queue/delete；禁止删除推理数据库行、生成文件、outputs 或缓存。删除后 Studio task/file 路由返回 404，但底层推理任务和文件继续保留。

使用短事务；不要持有 SQLite 写事务等待 Inference API 网络请求。
