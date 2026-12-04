# 05 — 安全与隐私

## Authentication
- Argon2id password hash。
- Session token 使用密码学安全随机数，DB 只存 token hash。
- Cookie HttpOnly、SameSite=Lax、Path=/、TTL 7 天。
- logout/过期立即失效。
- Session/CSRF token 不进 localStorage、URL 或日志。

## CSRF
- `/api/auth/me` 返回 CSRF token，前端只存内存。
- 所有登录态 POST/DELETE 需要 `X-CSRF-Token`。
- 注册/登录校验 Origin/Referer 同源。
- 不开放通配 CORS。

## Ownership
- user_id 只从后端 Session 解析，不信任客户端传值。
- 历史查询、任务查询、文件读取、删除都必须带当前 user_id。
- 非本人资源统一 404。
- 删除 SQL 必须包含 user_id。

## 删除红线
删除只允许删除 `studio_task_history` 中当前用户的行。不得：
- 调用 InferenceClient；
- 向 Inference API 发 DELETE；
- 调用 ComfyUI history/queue/delete；
- 删除任何生成文件；
- 删除 Inference API 或 ComfyUI 数据库记录。

自动化测试必须用 spy/mock 证明删除时无下游调用，并验证模拟生成文件 hash 未变化。

## 网络
当前是内网 HTTP。`STUDIO_COOKIE_SECURE=false` 仅为兼容当前 HTTP；这不提供 TLS 加密。服务不得暴露公网。配置 HTTPS 后必须将 Secure 设为 true。8089/8090/8189/8190 不应因本次功能变成面向用户的入口。

## Logs
不得记录明文密码、Session/CSRF token、API Key、Cookie header、签名 URL。可记录 user_id、task_id、错误码，但避免记录可能含敏感内容的 prompt。
