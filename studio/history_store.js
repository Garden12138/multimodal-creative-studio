(function (root) {
  'use strict';

  var LEGACY_HISTORY_KEY = 'studio.v2.history';
  var HISTORY_KEYS = {
    image: 'studio.v3.history.image',
    video: 'studio.v3.history.video',
    music: 'studio.v3.history.music'
  };
  var MIGRATION_MARK = 'studio.v3.history.migrated';
  var MODALITIES = ['image', 'video', 'music'];

  function validRecord(item) {
    if (!item || typeof item.task_id !== 'string' || !/^[0-9a-f]{32}$/.test(item.task_id)) return false;
    if (typeof item.mode !== 'string' || typeof item.prompt !== 'string' || typeof item.created_at !== 'string') return false;
    if (item.media_type === 'image' || item.media_type === 'video') return true;
    if (item.media_type !== 'music' || item.mode !== 't2m') return false;
    if (item.lyrics != null && typeof item.lyrics !== 'string') return false;
    if (item.seed != null && typeof item.seed !== 'string') return false;
    if (typeof item.max_duration !== 'number' || !isFinite(item.max_duration)) return false;
    var modeSet = item.duration_mode != null && item.duration_mode !== '';
    var targetSet = item.target_duration_seconds != null && item.target_duration_seconds !== '';
    if (modeSet !== targetSet) return false;
    if (!modeSet) return true;
    if (item.duration_mode !== 'clip' && item.duration_mode !== 'full_song') return false;
    if (typeof item.target_duration_seconds !== 'number' || !isFinite(item.target_duration_seconds)) return false;
    if (Math.abs(item.max_duration - item.target_duration_seconds) > 1e-9) return false;
    if (item.duration_mode === 'clip') return item.target_duration_seconds === 15 || item.target_duration_seconds === 30 || item.target_duration_seconds === 60;
    return item.target_duration_seconds >= 180 && item.target_duration_seconds <= 300 && Math.floor(item.target_duration_seconds) === item.target_duration_seconds;
  }

  function normalizeRecord(item) {
    return {
      task_id: item.task_id,
      media_type: item.media_type,
      mode: item.mode,
      prompt: item.prompt,
      size: item.media_type === 'image' && typeof item.size === 'string' ? item.size : '',
      duration: item.media_type === 'video' ? 5 : null,
      lyrics: item.media_type === 'music' && typeof item.lyrics === 'string' ? item.lyrics : '',
      max_duration: item.media_type === 'music' && typeof item.max_duration === 'number' ? item.max_duration : null,
      duration_mode: item.media_type === 'music' && (item.duration_mode === 'clip' || item.duration_mode === 'full_song') ? item.duration_mode : null,
      target_duration_seconds: item.media_type === 'music' && typeof item.target_duration_seconds === 'number' && isFinite(item.target_duration_seconds) ? item.target_duration_seconds : null,
      seed: item.media_type === 'music' && typeof item.seed === 'string' ? item.seed : null,
      created_at: item.created_at
    };
  }

  function persistedHistory(records) {
    var output = [];
    var limited = records.slice(-30);
    var index = 0;
    for (index = 0; index < limited.length; index += 1) {
      var item = limited[index];
      var stored = {
        task_id: item.task_id,
        media_type: item.media_type,
        mode: item.mode,
        prompt: item.prompt,
        size: item.media_type === 'image' ? item.size : '',
        duration: item.media_type === 'video' ? 5 : null,
        created_at: item.created_at
      };
      if (item.media_type === 'music') {
        stored.lyrics = typeof item.lyrics === 'string' ? item.lyrics : '';
        stored.max_duration = item.max_duration;
        stored.seed = typeof item.seed === 'string' ? item.seed : null;
        if (item.duration_mode === 'clip' || item.duration_mode === 'full_song') stored.duration_mode = item.duration_mode;
        if (typeof item.target_duration_seconds === 'number' && isFinite(item.target_duration_seconds)) {
          stored.target_duration_seconds = item.target_duration_seconds;
        }
      }
      output.push(stored);
    }
    return output;
  }

  function readStoredList(storage, key) {
    var raw;
    try {
      raw = storage.getItem(key);
    } catch (error) {
      return {ok: false, records: []};
    }
    if (raw == null || raw === '') return {ok: true, records: []};
    try {
      var parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return {ok: true, records: []};
      return {ok: true, records: parsed.filter(validRecord).map(normalizeRecord)};
    } catch (error) {
      return {ok: false, records: []};
    }
  }

  function fingerprint(text) {
    var hash = 0;
    var index = 0;
    for (index = 0; index < text.length; index += 1) {
      hash = Math.imul(hash, 31) + text.charCodeAt(index) | 0;
    }
    return String(text.length) + ':' + String(hash);
  }

  function byTime(left, right) {
    return new Date(left.created_at) - new Date(right.created_at);
  }

  function migrateStoredHistories(storage) {
    var histories = {image: [], video: [], music: []};
    var readsOk = true;
    MODALITIES.forEach(function (kind) {
      var read = readStoredList(storage, HISTORY_KEYS[kind]);
      if (!read.ok) readsOk = false;
      histories[kind] = read.records;
    });
    if (!readsOk) return {ok: false, migrated: false, histories: histories};

    var legacyRaw;
    try {
      legacyRaw = storage.getItem(LEGACY_HISTORY_KEY);
    } catch (error) {
      return {ok: false, migrated: false, histories: histories};
    }
    if (legacyRaw == null) return {ok: true, migrated: false, histories: histories};

    var mark;
    try {
      mark = storage.getItem(MIGRATION_MARK);
    } catch (error) {
      return {ok: false, migrated: false, histories: histories};
    }
    var print = fingerprint(legacyRaw);
    if (mark === print) return {ok: true, migrated: false, histories: histories};

    var legacy;
    try {
      legacy = JSON.parse(legacyRaw);
    } catch (error) {
      return {ok: false, migrated: false, histories: histories};
    }
    if (!Array.isArray(legacy)) return {ok: true, migrated: false, histories: histories};

    MODALITIES.forEach(function (kind) {
      var seen = {};
      histories[kind].forEach(function (item) {
        seen[item.task_id] = true;
      });
      legacy.forEach(function (item) {
        if (!validRecord(item) || item.media_type !== kind || seen[item.task_id]) return;
        histories[kind].push(normalizeRecord(item));
        seen[item.task_id] = true;
      });
      histories[kind].sort(byTime);
      if (histories[kind].length > 30) histories[kind] = histories[kind].slice(-30);
    });

    var legacyBefore = legacyRaw;
    try {
      MODALITIES.forEach(function (kind) {
        storage.setItem(HISTORY_KEYS[kind], JSON.stringify(persistedHistory(histories[kind])));
      });
      storage.setItem(MIGRATION_MARK, print);
    } catch (error) {
      return {ok: false, migrated: false, histories: histories, legacyUntouched: storage.getItem(LEGACY_HISTORY_KEY) === legacyBefore};
    }
    return {
      ok: true,
      migrated: true,
      histories: histories,
      legacyUntouched: storage.getItem(LEGACY_HISTORY_KEY) === legacyBefore
    };
  }

  var ACCOUNT_IMPORT_MARK = 'studio.v3.account_import';
  var BROWSER_ID_KEY = 'studio.v3.browser_id';

  function makeUuid() {
    var bytes = new Uint8Array(16);
    var cryptoObj = root.crypto;
    var index = 0;
    if (cryptoObj && cryptoObj.getRandomValues) cryptoObj.getRandomValues(bytes);
    else {
      for (index = 0; index < 16; index += 1) bytes[index] = Math.floor(Math.random() * 256);
    }
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    var hex = [];
    for (index = 0; index < 16; index += 1) hex.push((bytes[index] + 256).toString(16).slice(1));
    return hex.slice(0, 4).join('') + '-' + hex.slice(4, 6).join('') + '-' + hex.slice(6, 8).join('') + '-' + hex.slice(8, 10).join('') + '-' + hex.slice(10, 16).join('');
  }

  function browserId(storage) {
    var current = '';
    try { current = storage.getItem(BROWSER_ID_KEY) || ''; } catch (error) { return ''; }
    if (/^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/.test(current)) return current;
    var created = makeUuid();
    try { storage.setItem(BROWSER_ID_KEY, created); } catch (error) { return ''; }
    return created;
  }

  function importCandidates(storage) {
    var migrated = migrateStoredHistories(storage);
    if (!migrated.ok) return {ok: false, items: []};
    var items = [];
    MODALITIES.forEach(function (kind) {
      (migrated.histories[kind] || []).forEach(function (item) { items.push(item); });
    });
    return {ok: true, items: items};
  }

  function accountImportMark(storage) {
    try { return storage.getItem(ACCOUNT_IMPORT_MARK); } catch (error) { return null; }
  }

  function rememberAccountImport(storage, mark) {
    if (!mark || mark.ok !== true) return {saved: false};
    try {
      storage.setItem(ACCOUNT_IMPORT_MARK, JSON.stringify({
        browser_id: mark.browser_id,
        user_id: mark.user_id,
        imported_at: mark.imported_at
      }));
    } catch (error) {
      return {saved: false};
    }
    var legacy = null;
    try { legacy = storage.getItem(LEGACY_HISTORY_KEY); } catch (error) { legacy = null; }
    return {saved: true, legacy: legacy};
  }

  root.StudioHistory = {
    LEGACY_HISTORY_KEY: LEGACY_HISTORY_KEY,
    HISTORY_KEYS: HISTORY_KEYS,
    MIGRATION_MARK: MIGRATION_MARK,
    ACCOUNT_IMPORT_MARK: ACCOUNT_IMPORT_MARK,
    BROWSER_ID_KEY: BROWSER_ID_KEY,
    validRecord: validRecord,
    normalizeRecord: normalizeRecord,
    persistedHistory: persistedHistory,
    migrateStoredHistories: migrateStoredHistories,
    browserId: browserId,
    importCandidates: importCandidates,
    accountImportMark: accountImportMark,
    rememberAccountImport: rememberAccountImport
  };
})(typeof window !== 'undefined' ? window : globalThis);
