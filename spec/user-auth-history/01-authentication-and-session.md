# 01 — 用户注册、登录与 Session

## 目标
公司内网用户可以注册、登录、退出，并在刷新或换浏览器后恢复账号状态。

## 账号
- 用户名 + 密码，可选 display_name。
- 用户名 3–32 字符，只允许 `[A-Za-z0-9._-]`，唯一且大小写不敏感。
- 密码 12–128 字符。
- Argon2id 哈希存储。
- `STUDIO_REGISTRATION_ENABLED=true|false` 控制自助注册，默认 true。
- 当前没有 SMTP：不做邮箱验证、邮件找回密码。
- 不做管理员后台、角色、SSO/OAuth。

## API
### POST `/api/auth/register`
请求：`{"username":"alice","password":"...","display_name":"Alice"}`  
成功 201，设置 Session Cookie 并返回 user + csrf_token。注册成功自动登录。

### POST `/api/auth/login`
请求：`{"username":"alice","password":"..."}`  
成功 200，设置 Cookie 并返回 user + csrf_token。失败统一 401，不区分用户名不存在或密码错误。

### GET `/api/auth/me`
有效 Session 返回当前用户和 CSRF token；无效/过期返回 401。

### POST `/api/auth/logout`
需要 `X-CSRF-Token`，撤销 Session、清除 Cookie，成功 204。

## Session
- Cookie 名 `studio_session`。
- 使用至少 32 bytes 密码学安全随机 token。
- DB 只保存 token hash，不保存原始 token。
- HttpOnly、SameSite=Lax、Path=/、Max-Age 默认 7 天。
- `STUDIO_COOKIE_SECURE=false` 用于当前 HTTP 内网；HTTPS 时设 true。
- Session 过期和 logout 撤销必须后端生效。
- JS 不得获取或持久化 Session token。

## CSRF
- `/api/auth/me` 返回当前 Session 的 CSRF token。
- 前端只放 JS 内存，所有已登录状态变更 POST/DELETE 带 `X-CSRF-Token`。
- 注册/登录校验同源 Origin/Referer。
- 不开放任意 CORS。

## 环境变量
| 名称 | 默认 | 用途 |
|---|---|---|
| `STUDIO_REGISTRATION_ENABLED` | `true` | 自助注册开关 |
| `STUDIO_USER_DB_PATH` | `<repo>/data/studio-users.sqlite3` | 用户/历史数据库 |
| `STUDIO_SESSION_TTL_SECONDS` | `604800` | Session 7 天 |
| `STUDIO_COOKIE_SECURE` | `false` | 当前 HTTP 内网；HTTPS 时 true |

注册和登录需增加基本失败限流。日志禁止记录密码、Session token、CSRF token。
