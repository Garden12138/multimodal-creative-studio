from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "studio" / "history_store.js"


def run_store(body: str) -> dict:
    script = STORE.read_text(encoding="utf-8") + "\n" + body
    result = subprocess.run(["node", "-e", script], check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return json.loads(result.stdout)


class HistoryStoreTests(unittest.TestCase):
    def test_script_parses(self):
        result = subprocess.run(["node", "--check", str(STORE)], check=False, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_mixed_legacy_records_migrate_without_duplicates_or_overwrite(self):
        report = run_store(
            r"""
const storage = {
  data: {},
  getItem(key) { return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null; },
  setItem(key, value) { this.data[key] = String(value); }
};
const imageId = '1'.repeat(32);
const videoId = '2'.repeat(32);
const musicId = '3'.repeat(32);
const keptId = '4'.repeat(32);
storage.data[StudioHistory.HISTORY_KEYS.image] = JSON.stringify([{
  task_id: keptId, media_type: 'image', mode: 't2i', prompt: 'newer image', size: '2048x2048', created_at: '2026-12-01T00:00:00Z'
}]);
storage.data[StudioHistory.LEGACY_HISTORY_KEY] = JSON.stringify([
  {task_id: imageId, media_type: 'image', mode: 't2i', prompt: 'old lake', size: '1024x1024', duration: null, created_at: '2026-11-16T00:00:00Z'},
  null,
  {task_id: 'bad', media_type: 'video', mode: 't2v', prompt: 'broken', created_at: '2026-11-16T00:00:01Z'},
  {task_id: videoId, media_type: 'video', mode: 't2v', prompt: 'old walk', created_at: '2026-11-16T00:00:02Z'},
  {task_id: musicId, media_type: 'music', mode: 't2m', prompt: 'city pop', lyrics: '[Verse]\nNeon', max_duration: 15, seed: '9007199254740993', created_at: '2026-12-01T01:00:00Z'},
  {task_id: keptId, media_type: 'image', mode: 't2i', prompt: 'legacy should not win', size: '1024x1024', created_at: '2026-11-01T00:00:00Z'}
]);
const legacyBefore = storage.data[StudioHistory.LEGACY_HISTORY_KEY];
const first = StudioHistory.migrateStoredHistories(storage);
const second = StudioHistory.migrateStoredHistories(storage);
const image = JSON.parse(storage.data[StudioHistory.HISTORY_KEYS.image]);
const video = JSON.parse(storage.data[StudioHistory.HISTORY_KEYS.video]);
const music = JSON.parse(storage.data[StudioHistory.HISTORY_KEYS.music]);
console.log(JSON.stringify({
  ok: first.ok && second.ok,
  migratedOnce: first.migrated === true && second.migrated === false,
  legacySame: storage.data[StudioHistory.LEGACY_HISTORY_KEY] === legacyBefore,
  imagePrompts: image.map(item => item.prompt),
  imageSize: image.find(item => item.task_id === keptId).size,
  videoPrompt: video[0].prompt,
  musicSeed: music[0].seed,
  musicLyrics: music[0].lyrics,
  counts: [image.length, video.length, music.length]
}));
"""
        )
        self.assertTrue(report["ok"])
        self.assertTrue(report["migratedOnce"])
        self.assertTrue(report["legacySame"])
        self.assertEqual(report["imagePrompts"], ["old lake", "newer image"])
        self.assertEqual(report["imageSize"], "2048x2048")
        self.assertEqual(report["videoPrompt"], "old walk")
        self.assertEqual(report["musicSeed"], "9007199254740993")
        self.assertIn("\n", report["musicLyrics"])
        self.assertEqual(report["counts"], [2, 1, 1])

    def test_each_modality_keeps_its_own_thirty_records(self):
        report = run_store(
            r"""
function record(kind, index) {
  const id = index.toString(16).padStart(32, 'a');
  const item = {
    task_id: id,
    media_type: kind,
    mode: kind === 'image' ? 't2i' : kind === 'video' ? 't2v' : 't2m',
    prompt: kind + '-' + index,
    created_at: '2026-11-01T00:' + String(index).padStart(2, '0') + ':00Z'
  };
  if (kind === 'music') { item.lyrics = ''; item.max_duration = 15; item.seed = null; }
  if (kind === 'image') item.size = '1024x1024';
  return item;
}
const legacy = [];
for (let index = 0; index < 31; index += 1) {
  legacy.push(record('image', index));
  legacy.push(record('video', index));
}
legacy.push(record('music', 1));
const storage = {
  data: {[StudioHistory.LEGACY_HISTORY_KEY]: JSON.stringify(legacy)},
  getItem(key) { return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null; },
  setItem(key, value) { this.data[key] = String(value); }
};
StudioHistory.migrateStoredHistories(storage);
console.log(JSON.stringify({
  image: JSON.parse(storage.data[StudioHistory.HISTORY_KEYS.image]).length,
  video: JSON.parse(storage.data[StudioHistory.HISTORY_KEYS.video]).length,
  music: JSON.parse(storage.data[StudioHistory.HISTORY_KEYS.music]).length,
  imageKept: JSON.parse(storage.data[StudioHistory.HISTORY_KEYS.image])[0].prompt
}));
"""
        )
        self.assertEqual(report["image"], 30)
        self.assertEqual(report["video"], 30)
        self.assertEqual(report["music"], 1)
        self.assertEqual(report["imageKept"], "image-1")

    def test_failed_write_does_not_mark_success_or_drop_legacy(self):
        report = run_store(
            r"""
const legacy = JSON.stringify([{
  task_id: 'a'.repeat(32), media_type: 'image', mode: 't2i', prompt: 'lake', size: '1024x1024', created_at: '2026-11-16T00:00:00Z'
}]);
const storage = {
  data: {[StudioHistory.LEGACY_HISTORY_KEY]: legacy},
  getItem(key) { return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null; },
  setItem(key, value) {
    if (key === StudioHistory.MIGRATION_MARK) throw new Error('quota');
    this.data[key] = String(value);
  }
};
const result = StudioHistory.migrateStoredHistories(storage);
console.log(JSON.stringify({
  ok: result.ok,
  migrated: result.migrated,
  legacySame: storage.data[StudioHistory.LEGACY_HISTORY_KEY] === legacy,
  marked: Object.prototype.hasOwnProperty.call(storage.data, StudioHistory.MIGRATION_MARK),
  imageWritten: Object.prototype.hasOwnProperty.call(storage.data, StudioHistory.HISTORY_KEYS.image)
}));
"""
        )
        self.assertFalse(report["ok"])
        self.assertFalse(report["migrated"])
        self.assertTrue(report["legacySame"])
        self.assertFalse(report["marked"])
        self.assertTrue(report["imageWritten"])

    def test_corrupt_legacy_json_is_left_in_place(self):
        report = run_store(
            r"""
const storage = {
  data: {[StudioHistory.LEGACY_HISTORY_KEY]: '{'},
  getItem(key) { return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null; },
  setItem(key, value) { this.data[key] = String(value); }
};
const result = StudioHistory.migrateStoredHistories(storage);
console.log(JSON.stringify({
  ok: result.ok,
  legacy: storage.data[StudioHistory.LEGACY_HISTORY_KEY],
  marked: storage.getItem(StudioHistory.MIGRATION_MARK)
}));
"""
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["legacy"], "{")
        self.assertIsNone(report["marked"])

    def test_failed_account_import_does_not_mark_or_clear_legacy(self):
        report = run_store(
            r"""
const storage = {
  data: {[StudioHistory.LEGACY_HISTORY_KEY]: '[{"task_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","media_type":"image","mode":"t2i","prompt":"lake","created_at":"2026-11-16T00:00:00Z"}]'},
  getItem(key) { return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null; },
  setItem(key, value) { this.data[key] = String(value); },
  removeItem(key) { delete this.data[key]; }
};
const before = storage.getItem(StudioHistory.LEGACY_HISTORY_KEY);
const failed = StudioHistory.rememberAccountImport(storage, {ok:false, browser_id:'x', user_id:'y'});
const markAfterFailure = storage.getItem(StudioHistory.ACCOUNT_IMPORT_MARK);
const saved = StudioHistory.rememberAccountImport(storage, {
  ok:true,
  browser_id:'11111111-1111-4111-8111-111111111111',
  user_id:'user-1',
  imported_at:'2026-12-02T00:00:00Z'
});
console.log(JSON.stringify({
  failed: failed.saved,
  markAfterFailure: markAfterFailure,
  saved: saved.saved,
  legacy: storage.getItem(StudioHistory.LEGACY_HISTORY_KEY) === before,
  mark: storage.getItem(StudioHistory.ACCOUNT_IMPORT_MARK)
}));
"""
        )
        self.assertFalse(report["failed"])
        self.assertIsNone(report["markAfterFailure"])
        self.assertTrue(report["saved"])
        self.assertTrue(report["legacy"])
        self.assertIn("user-1", report["mark"])

    def test_new_music_duration_round_trips_and_old_music_still_loads(self):
        report = run_store(
            r"""
function storageFor(data) {
  return {
    data: data,
    getItem(key) { return Object.prototype.hasOwnProperty.call(this.data, key) ? this.data[key] : null; },
    setItem(key, value) { this.data[key] = String(value); }
  };
}
const oldMusic = {
  task_id: 'a'.repeat(32),
  media_type: 'music',
  mode: 't2m',
  prompt: 'old',
  lyrics: '',
  max_duration: 15,
  seed: null,
  created_at: '2026-12-01T00:00:00Z'
};
const fullSong = {
  task_id: 'b'.repeat(32),
  media_type: 'music',
  mode: 't2m',
  prompt: 'full',
  lyrics: '[Verse]\nStay',
  max_duration: 240,
  duration_mode: 'full_song',
  target_duration_seconds: 240,
  seed: '9007199254740993',
  created_at: '2026-12-08T00:00:00Z'
};
const broken = Object.assign({}, fullSong, {task_id: 'c'.repeat(32), max_duration: 15});
const normalized = StudioHistory.normalizeRecord(fullSong);
const stored = StudioHistory.persistedHistory([normalized, StudioHistory.normalizeRecord(oldMusic)]) ;
const storage = storageFor({
  [StudioHistory.LEGACY_HISTORY_KEY]: JSON.stringify([oldMusic, fullSong, broken])
});
const migrated = StudioHistory.migrateStoredHistories(storage);
const music = migrated.histories.music;
console.log(JSON.stringify({
  oldValid: StudioHistory.validRecord(oldMusic),
  fullValid: StudioHistory.validRecord(fullSong),
  brokenValid: StudioHistory.validRecord(broken),
  mode: normalized.duration_mode,
  target: normalized.target_duration_seconds,
  storedMode: stored[0].duration_mode,
  storedTarget: stored[0].target_duration_seconds,
  oldStoredHasMode: Object.prototype.hasOwnProperty.call(stored[1], 'duration_mode'),
  migrated: migrated.ok,
  prompts: music.map(item => item.prompt),
  restoredTarget: music.find(item => item.prompt === 'full').target_duration_seconds
}));
"""
        )
        self.assertTrue(report["oldValid"])
        self.assertTrue(report["fullValid"])
        self.assertFalse(report["brokenValid"])
        self.assertEqual(report["mode"], "full_song")
        self.assertEqual(report["target"], 240)
        self.assertEqual(report["storedMode"], "full_song")
        self.assertEqual(report["storedTarget"], 240)
        self.assertFalse(report["oldStoredHasMode"])
        self.assertTrue(report["migrated"])
        self.assertEqual(report["prompts"], ["old", "full"])
        self.assertEqual(report["restoredTarget"], 240)


if __name__ == "__main__":
    unittest.main()
