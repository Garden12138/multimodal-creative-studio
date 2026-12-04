# 03 — Studio Auth / History API Contract

Base URL：`http://192.168.10.104:8088`。除健康检查、注册、登录外均要求 Session Cookie。

## Authentication
- `POST /api/auth/register`
- `POST /api/auth/login`
- `GET /api/auth/me`
- `POST /api/auth/logout`

注册/登录 JSON：
```json
{"username":"alice","password":"long-password","display_name":"Alice"}
```
成功返回：
```json
{
  "user":{"id":"uuid","username":"alice","display_name":"Alice"},
  "csrf_token":"opaque-token"
}
```
Session token 只通过 HttpOnly Cookie 发送，绝不出现在 JSON。

## History
### GET `/api/history?media_type=image&limit=30&offset=0`
只返回当前用户记录：
```json
{
  "items":[{
    "task_id":"32-char-hex-task-id",
    "media_type":"video",
    "mode":"t2v",
    "prompt":"a cinematic cat walking",
    "params":{"duration":5},
    "created_at":"2026-12-02T02:00:00Z"
  }],
  "limit":30,
  "offset":0,
  "has_more":false
}
```
前端按时间升序渲染。

### POST `/api/history/import`
显式导入当前浏览器旧 localStorage：
```json
{
  "browser_id":"browser-install-uuid",
  "items":[{
    "task_id":"32-char-hex-task-id",
    "media_type":"image",
    "mode":"t2i",
    "prompt":"lake sunrise",
    "size":"1024x1024",
    "created_at":"2026-11-16T10:00:00Z"
  }]
}
```
成功返回 imported/skipped/total；相同用户重复导入幂等；browser_id 已属于其他用户时 409。

### DELETE `/api/history/{media_type}/{task_id}`
删除当前用户单条 Studio 历史，成功 204；非本人/不存在 404。

### DELETE `/api/history?media_type=video`
清空当前用户指定工作区，返回 `{"deleted":12}`。

### DELETE `/api/history`
清空当前用户全部历史，返回 `{"deleted":12}`。

批量删除同样只删除 Studio 历史关联。

## 现有路由增加认证
- POST `/api/generate/image`
- POST `/api/generate/video`
- POST `/api/generate/music`
- GET `/api/tasks/{media_type}/{task_id}`
- GET `/api/tasks/{media_type}/{task_id}/file`

生成成功后将 task_id 归属当前 Session 用户。任务查询/文件读取先检查归属。`GET /api/health` 可匿名，但不得泄漏密钥、用户信息、绝对路径、签名 URL。

错误沿用当前 Studio 格式：
```json
{"error":{"code":"AUTH_REQUIRED","message":"请先登录。","task_id":null}}
```
建议：401 未登录/密码错误；403 CSRF/注册关闭；409 用户名重复/browser_id 冲突；404 非本人资源；422 输入无效；429 限流。
