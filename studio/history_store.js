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
    return typeof item.max_duration === 'number' && isFinite(item.max_duration);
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

  root.StudioHistory = {
    LEGACY_HISTORY_KEY: LEGACY_HISTORY_KEY,
    HISTORY_KEYS: HISTORY_KEYS,
    MIGRATION_MARK: MIGRATION_MARK,
    validRecord: validRecord,
    normalizeRecord: normalizeRecord,
    persistedHistory: persistedHistory,
    migrateStoredHistories: migrateStoredHistories
  };
})(typeof window !== 'undefined' ? window : globalThis);
