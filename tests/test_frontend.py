from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FrontendContractTests(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "index.html").read_text(encoding="utf-8")

    def test_page_keeps_image_and_video_controls(self):
        for required in (
            "图片",
            "视频",
            "音乐",
            "1024x1024",
            "2048x2048",
            "文生视频",
            "图生视频",
            "首末帧视频",
            "5 秒视频",
            "pick-image",
            "pick-video",
            "pick-music",
            "/api/health",
            "/api/generate/image",
            "/api/generate/video",
            "/api/generate/music",
            "/api/auth/login",
            "/api/auth/register",
            "/api/auth/me",
            "/api/history",
            "退出登录",
            "还没有账号",
            "返回登录",
            "id=\"login-panel\"",
            "id=\"register-panel\" hidden",
            "导入到当前账号",
            "暂不导入",
            "清空当前工作区",
            "清空全部历史",
            "删除这条记录",
            "加载更早记录",
        ):
            self.assertIn(required, self.html)
        self.assertNotIn("rememberTask(", self.html)
        logout = self.html[self.html.index("async function logout") : self.html.index("function startTimers")]
        self.assertLess(logout.index("response.status === 204"), logout.index("resetWorkspaceMemory("))
        self.assertIn("response.status === 401", logout)
        self.assertIn("退出登录失败，请检查网络后重试。", logout)
        self.assertLess(logout.index("退出登录失败，请检查网络后重试。"), logout.index("response.status === 204"))
        for banned in ("/api/v1/tasks", "8089", "8189", "8190", "8191", "8090", "comfyui", "INFERENCE_API_KEY", "innerHTML"):
            self.assertNotIn(banned, self.html)

    def test_history_stores_only_the_task_index(self):
        store = (ROOT / "studio" / "history_store.js").read_text(encoding="utf-8")
        self.assertIn("studio.v2.history", store)
        self.assertIn("studio.v3.history.image", store)
        self.assertIn("studio.v3.history.video", store)
        self.assertIn("studio.v3.history.music", store)
        self.assertIn("/assets/history-store.js", self.html)
        start = store.index("function persistedHistory")
        block = store[start : store.index("function ", start + 1)]
        for field in (
            "task_id",
            "media_type",
            "mode",
            "prompt",
            "size",
            "duration",
            "created_at",
            "lyrics",
            "max_duration",
            "seed",
            "duration_mode",
            "target_duration_seconds",
        ):
            self.assertIn(field, block)
        for banned in ("status", "signature", "url", "api_key", "Authorization", "expires"):
            self.assertNotIn(banned, block)

    def test_terminal_states_stop_polling_and_submission_is_not_retried(self):
        self.assertIn("const TERMINAL_STATUS = new Set(['succeeded', 'failed', 'needs_review'])", self.html)
        self.assertIn("排队中", self.html)
        self.assertIn("生成中", self.html)
        self.assertIn("已完成", self.html)
        self.assertIn("失败", self.html)
        self.assertIn("提交状态不确定", self.html)
        self.assertIn("不会自动重新提交", self.html)
        self.assertIn("setInterval(() => { void startPoll(false); }, 5000)", self.html)
        submit = self.html[self.html.index("addEventListener('submit'") :]
        self.assertLess(submit.index("if (!body.task_id)"), submit.index("loadHistories("))
        self.assertLess(submit.index("loadHistories("), submit.index("$('prompt').value = ''"))
        self.assertEqual(submit.count("/api/generate/image"), 1)
        self.assertEqual(submit.count("/api/generate/video"), 1)
        self.assertEqual(submit.count("/api/generate/music"), 1)
        self.assertNotIn("while (", self.html)
        self.assertIn("/api/tasks/${encodeURIComponent(record.media_type)}/${encodeURIComponent(record.task_id)}", self.html)
        self.assertIn("download=1", self.html)

    def test_music_page_contract(self):
        self.assertIn('id="pick-music"', self.html)
        self.assertIn('id="lyrics"', self.html)
        self.assertIn('id="seed"', self.html)
        self.assertIn('type="text"', self.html)
        self.assertIn('inputmode="numeric"', self.html)
        self.assertIn("18446744073709551615", self.html)
        self.assertIn("可能已经提交，请勿自动重试", self.html)
        self.assertIn("暂时无法查询", self.html)
        self.assertIn("document.createElement('audio')", self.html)
        self.assertIn("preload = 'metadata'", self.html)
        self.assertIn("audio.controls = true", self.html)
        self.assertNotIn('id="stage"', self.html)
        self.assertNotIn("mode-music", self.html)
        self.assertNotIn("试听", self.html)
        self.assertIn("短音乐", self.html)
        self.assertIn("完整歌曲", self.html)
        self.assertIn("目标时长", self.html)
        self.assertIn("实际时长未能读取", self.html)
        self.assertIn("旧的自由时长预算", self.html)
        self.assertIn("已等待", self.html)
        self.assertIn("formatActualDuration(task.actual_duration_seconds, task.duration_mode)", self.html)
        self.assertIn("duration_mode:durationChoice.mode", self.html)
        self.assertIn("target_duration_seconds:durationChoice.seconds", self.html)
        for seconds, mode in (
            ("15", "clip"),
            ("30", "clip"),
            ("60", "clip"),
            ("180", "full_song"),
            ("210", "full_song"),
            ("240", "full_song"),
            ("255", "full_song"),
            ("300", "full_song"),
        ):
            self.assertIn(f'data-duration="{seconds}"', self.html)
            self.assertIn(f'data-mode="{mode}"', self.html)
        for label in ("15 秒", "30 秒", "60 秒", "3 分钟", "3.5 分钟", "4 分钟", "4.25 分钟", "5 分钟"):
            self.assertIn(label, self.html)
        self.assertIn("刷新文件状态", self.html)
        self.assertIn("重新加载文件", self.html)
        self.assertNotIn("custom-duration", self.html)
        self.assertNotIn("浏览器时长", self.html)
        self.assertNotIn("90 分钟", self.html)
        self.assertNotIn("尚未真实验证", self.html)
        self.assertNotIn("max_duration:maxDuration", self.html)
        self.assertNotIn("heard.textContent = Number.isFinite(audio.duration)", self.html)
        self.assertIn("textContent", self.html)
        self.assertNotIn("autoplay", self.html)
        seed_start = self.html.index("function canonicalSeed")
        seed_block = self.html[seed_start : self.html.index("function ", seed_start + 1)]
        for banned in ("Number", "parseInt", "parseFloat", "BigInt"):
            self.assertNotIn(banned, seed_block)


if __name__ == "__main__":
    unittest.main()
