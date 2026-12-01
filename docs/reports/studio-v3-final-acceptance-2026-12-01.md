# Studio V3 最终页面验收

结论：**PASS_WITH_LIMITATIONS**

这是 2026-12-01 对已部署 Studio 的真实页面验收，不是 Mock。人工试听已经通过，Cursor 与 Chrome 的历史差异也已确认是两套浏览器存储，不是数据丢失。没有读取服务器上的 Git SHA，部署版本以用户确认为准；页面行为与 `62c28ae` 一致。仍有三项没有实际执行，所以整份验收不改成无限制 PASS。说明见 7.6。

## 7.1 基本信息

| 项 | 值 |
|---|---|
| 验收时间 | 2026-12-01 16:19–16:32（UTC+8） |
| 本地分支 | `feature/music3-integration` |
| 本地 HEAD | `62c28ae3ccc5b8cf976ed74e005f93b9b2228f5b` |
| 服务器版本 | 用户确认已部署该提交。本次没有 SSH，不能把本地 HEAD 当作服务器 SHA 证据 |
| Studio | `http://192.168.10.104:8088/` |
| 浏览器 | Cursor 内置浏览器，Chrome 150 / Electron 43，macOS，视口 1920px |
| 本地测试 | 仓库 `.venv`，Python 3.10 |
| `/api/health` | `web/inference/image/video/music` 均为 ok。页面文案为「图片在线 · 视频在线 · 音乐在线」 |

页面加载了 `/assets/history-store.js`，没有左侧试听栏，没有 `mode-music`。观察到的网络请求都在 `192.168.10.104:8088`。验收过程中没有未处理的 JavaScript 异常。工作区除原有未跟踪目录 `multimodal-creative-studio-spec-v1/` 外，开始时没有业务改动。

## 7.2 测试结果

| 用例 | 项目 | 实际操作 | 实际结果 | 状态 | 证据 |
|---|---|---|---|---|---|
| E2E-01 | 三种工作台布局 | 切换图片、视频、音乐 | 都是顶栏、对话、底部输入。音乐没有左侧试听栏。选中态和控件随模态变化。1920px 无横向溢出 | PASS | `01` `02` `03` |
| E2E-02 | 历史隔离与迁移 | 只读查看 localStorage，并切换三个工作台、刷新 | 本浏览器已有 2026-11-16 的 `studio.v2.history`：2 张图片、3 条视频。已拆入三个 v3 键，旧键仍在，刷新不重复。图片只显示图片，视频只显示视频，音乐在生成前是 0 条 | PASS | 下文存储清单；`01` `02` `03` |
| E2E-03 | 草稿隔离 | 三种模态分别输入后来回切换，未提交 | 图片描述和 2048、视频描述和 i2v、音乐歌词/30 秒/种子各自保留。图生视频出现上传区，首末帧出现两张图位。无效时长被拒绝且没有 POST。测完已清空这些草稿 | PASS | 页面读取结果 |
| E2E-04 | 音乐真实生成 | 页面只提交一次 15 秒音乐 | 得到 `82212e1db87a44df8916fead4be387a9`。1.5 秒时为排队中，约 12 秒截图时已是生成中。最终 succeeded。结果卡有原生播放器。请求最大时长 15 秒，浏览器时长约 14.99 秒 | PASS | `04` `05` `06` |
| E2E-05 | 生成中恢复与切换 | 生成期间刷新，并切到图片、视频再回音乐 | 任务编号不变。刷新和切换没有新的音乐 POST。查询一直使用该 task_id。图片、视频工作台不出现这条音乐 | PASS | 刷新后的网络与页面文本 |
| E2E-06 | 音乐播放与下载 | 播放、暂停、拖到 5 秒、放到结尾、再播，并跨过轮询 | 播放后 `paused=false`，时间前进。暂停有效。拖动后时间为 5。轮询后仍是同一个播放器，并自然播到结束。再次播放从 0.36 秒继续。下载 200、`audio/mpeg`、492609 字节、`studio_82212e1d.mp3`。Range `bytes=0-1` 为 206、2 字节、`bytes 0-1/492609`。没有第二条真实音乐，未测互斥暂停。听感在页面验收当时没有用扬声器确认，收尾时由用户实际试听后记为 PASS，见 7.6 | 播放与下载 PASS；听感 PASS（7.6）；第二条 NOT_RUN | `07` `08` |
| E2E-07 | 图片回归 | 复用已有两张图，未新生成 | 预览可见，下载为 200、`image/png`、1691930 字节。刷新后仍在。2048 选项仍在。图片数量保持 2，没有改视频或音乐历史 | PASS | `09` `11` |
| E2E-08 | 视频回归 | 复用已有文生、图生、首末帧，未新生成 | 三条都是 `readyState=4`、608×352、时长 5.166688 秒、无媒体错误。文生视频实际播放到 0.76 秒后暂停。图生和首末帧控件已检查，没有再跑 GPU | PASS；新的图生/首末帧生成 NOT_RUN | `10` `12` |
| E2E-09 | 最终历史 | 再次切换三种工作台 | 图片 2、视频 3、音乐 1，task_id 不混。没有额外生成请求 | PASS | `11` `12` `13` |
| E2E-10 | 安全与无效输入 | 查看网络、页面脚本和一次非法时长 | 浏览器没有密钥，也没有上游签名 URL，没有直连 8090/8089/8189/8190/8191。非法时长提示且不 POST。没有主动制造服务故障 | PASS | 网络记录 |

`04-music-submitted.png` 拍摄时任务已经变成生成中。排队中是提交后 1.5 秒的页面文本，没有单独再截一张排队图。`11` 与 `09`、`12` 与 `10` 是同一次最终画面，因为历史就是这些已完成结果。

## 7.3 真实任务

| 模态 | task_id | 来源 | 参数 | 状态 | 耗时 | 文件 |
|---|---|---|---|---|---|---|
| 音乐 | `82212e1db87a44df8916fead4be387a9` | 本次新生成，只提交一次 | 指定 city pop caption、日文歌词、最大时长 15、seed `20261201` | succeeded | 提交于 08:21:18Z。367 秒时仍在生成，下一次查看时已完成，完成时间落在约 6.1 到 9.1 分钟之间 | MP3 492609 字节；浏览器时长 14.988481 秒 |
| 图片 | `0c2cf33e454b42b88107d12873eb8015` | 复用 2026-11-16 | `A quiet blue lake at sunrise, square photograph`，1024 | succeeded | 本次未重跑 | PNG 1691930 字节，可预览 |
| 图片 | `19de0523b23a4324b610a98666ed311a` | 复用 2026-11-16 | `A red paper boat on a mountain lake, square photograph` | succeeded | 本次未重跑 | 页面可预览和下载 |
| 视频 | `095752cc3f4846fabf48b2ce52d8dbaa` | 复用，文生 | `A paper boat drifts across a blue lake` | succeeded | 本次未重跑 | MP4 478396 字节，已播放 |
| 视频 | `0442ab0a3a38413ebcdab37b33eea1c0` | 复用，图生 | `The blue surface ripples gently` | succeeded | 本次未重跑 | 已加载，608×352 |
| 视频 | `9bf629c986ff4ac3aea6cecc63433b99` | 复用，首末帧 | `The scene shifts from blue water to an orange shore` | succeeded | 本次未重跑 | 已加载，608×352 |

本次没有新生成图片或视频。

## 7.4 先前四项反馈

1. **试听无反应：PASS。** 结果卡里的原生播放器可以播放、暂停、拖动和结束后重播。没有单独的试听按钮。扬声器试听见 7.6，结论为 PASS。
2. **不要左侧试听栏：PASS。** 三个工作台都是纵向对话，页面中不存在 `#stage`。
3. **图片历史：PASS。** 两张 2026-11-16 图片从旧键拆出，图片工作台只显示它们。记录在 Cursor 内置浏览器的 `localStorage`。
4. **视频历史：PASS。** 三条视频同样拆出并只在视频工作台显示。音乐生成没有改掉图片或视频记录。记录同样只在当时使用的那个浏览器里。

## 7.5 发布建议

**PASS_WITH_LIMITATIONS**

工作台、真实音乐生成、播放控制、下载、Range、图片和视频复用，以及 Cursor 内置浏览器里的历史隔离都通过。人工试听和浏览器存储差异已在 7.6 关闭。下面三项没有实际执行，不能改写成 PASS：

- 只有一条真实音乐，没有验证播放第二条时暂停第一条。
- 没有独立读取 104 上的 Git SHA。
- 没有新生成图片或视频。图生视频和首末帧复用的是 2026-11-16 的已完成结果。

这三项不表示已验收功能失败。页面验收证据和 13 张截图保留在 `docs/acceptance/2026-12-01/`，没有替换。截图和本报告的初稿已随 `42d9291` 提交。

## 本地自动化

与 104 页面验收分开记录。2026-12-01 16:21 在本仓库执行：

| 命令 | 结果 | exit |
|---|---|---|
| `.venv/bin/python -m pip check` | `No broken requirements found.` | 0 |
| `.venv/bin/python -m unittest discover -s tests -t .` | `Ran 52 tests in 0.975s`，`OK`。失败 0，跳过 0 | 0 |
| `.venv/bin/python -m compileall -q studio app.py tests` | 通过 | 0 |
| `node --check studio/history_store.js` | 通过 | 0 |
| `git diff --check` | 通过 | 0 |

有一条原有的 Starlette `httpx` 弃用警告，测试本身没有失败。

2026-12-01 17:54 在同一工作区复跑，仍然是本地 mock，不是 104：

| 命令 | 结果 | exit |
|---|---|---|
| `.venv/bin/python -m pip check` | `No broken requirements found.` | 0 |
| `.venv/bin/python -m unittest discover -s tests -t .` | `Ran 52 tests in 0.964s`，`OK`。通过 52，失败 0，跳过 0 | 0 |
| `.venv/bin/python -m compileall -q studio app.py tests scripts/prepare_env.py` | 通过 | 0 |
| `node --check studio/history_store.js` | 通过 | 0 |
| `bash -n`：`scripts/start.sh`、`stop.sh`、`status.sh`、`lib.sh` | 通过 | 0 |
| `git diff --check` | 通过 | 0 |
| 仓库内 Markdown 相对链接 | 检查 34 个，缺失 0。仓库没有独立链接检查器，这次用一次性脚本核对 | 0 |

音乐夹具 `tests/fixtures/music_contract.json` 的 `sha256` 为 `5335d78c2bd291c92ce5c47f171a98e843d0e0c2c7e0719092bfe07e1f0fd373`，44 字节，由现有音乐契约测试对照。当前仓库没有 `workflows/`，也没有 `check_workflows.py`。Studio 不携带 ComfyUI workflow，因此没有 workflow 文件可做 SHA-256 校验。

## 7.6 收尾时的人工确认

确认时间是 2026-12-01 发布收尾。这里只记录用户作出的人工结论，本轮没有重新打开 104，也没有再提交 GPU 任务。

### 音乐试听：PASS

用户已经实际试听任务 `82212e1db87a44df8916fead4be387a9` 生成的 Music3 音频。

- 音频可以正常播放。
- 实际试听没有发现明显问题。
- 人工试听通过。

页面验收当时只证明了播放器控件，没有把扬声器听感写成通过。该项从 MANUAL_REQUIRED 改为 PASS，依据是这次人工试听，不是补做的自动化测试。

### 浏览器历史：关闭，不记为缺陷

先前把「换到 Chrome 后看不到记录」留成待确认，是把 Cursor 内置浏览器和 Chrome 当成了同一份存储。

- 已查看的工作台记录保存在 Cursor 内置浏览器。
- 使用 Cursor 内置浏览器可以查看对应历史。
- 随后用 Chrome 打开没有这些记录，因为两个浏览器的存储相互隔离。
- 不需要同步 Chrome 与 Cursor 的历史。
- 不需要迁移这批历史。
- 不需要为此修改业务代码。

图片历史和视频历史的页面结论仍是 PASS。待确认项关闭。

### 仍未执行

- 第二条真实音乐的互斥暂停：NOT_RUN。
- 104 仓库 SHA 的独立读取：NOT_RUN。
- 新的图片生成、图生视频生成、首末帧生成：NOT_RUN。已有文件的预览、下载和文生视频播放仍然有效。

因此最终页面结论保持 **PASS_WITH_LIMITATIONS**。已通过的项目不被这三项取消。

## 截图

目录：`docs/acceptance/2026-12-01/`。均为这次真实页面截图。没有保存生成出来的 PNG、MP4 或 MP3。
