/* Neon Checkers - shared constants, profile storage and sound */

"use strict";

const BOARD_SIZE = 8;
const TILE_SIZE = 72;
const JOIN_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const JOIN_CODE_LENGTH = 6;
const PROFILE_KEY = "neon_checkers_profile_v1";
const PROFILE_SCHEMA = 1;
const FRIEND_MODES = ["LAN", "ONLINE"];
const MAX_ADDRESS_LENGTH = 8192;
const LAN_PREFIX = "NC-LAN#";
const ROOM_PREFIX = "NCF#";

/* ---------- small helpers ---------- */

function uuidHex() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  let out = "";
  for (const b of bytes) out += b.toString(16).padStart(2, "0");
  return out;
}

function stableLanId(profileId) {
  const hex = String(profileId || "").toLowerCase().replace(/[^0-9a-f]/g, "");
  return "lan" + hex.slice(0, 10).padEnd(10, "0");
}

function stableLanAddress(profileId) {
  return LAN_PREFIX + stableLanId(profileId);
}

function stableAddressFor(hostId) {
  return ROOM_PREFIX + String(hostId || "");
}

function isRoomAddress(text) {
  return /^NCF#[0-9a-f]{32}$/i.test(String(text || "").trim());
}

function isLanCode(text) {
  return String(text || "").trim().toUpperCase().startsWith(LAN_PREFIX);
}

function isSharingCode(text) {
  return isRoomAddress(text) || isLanCode(text);
}

function friendAddressFor(fid, address, mode) {
  const saved = String(address || "").trim();
  const cleanMode = String(mode || "").trim().toUpperCase();
  if (cleanMode === "LAN" || isLanCode(saved)) {
    return { address: stableLanAddress(fid), mode: "LAN" };
  }
  if (cleanMode === "ONLINE" || isRoomAddress(saved) || /^NC1\./i.test(saved)) {
    return { address: stableAddressFor(fid), mode: "ONLINE" };
  }
  return { address: saved, mode: FRIEND_MODES.includes(cleanMode) ? cleanMode : "" };
}

function friendAddressFromInput(fid, raw, fallbackMode) {
  const clean = String(raw || "").replace(/\s+/g, "");
  const fallback = String(fallbackMode || "").trim().toUpperCase();
  if (isLanCode(clean) || /^lan[0-9a-f]{10}$/i.test(clean) ||
      (!clean && fallback === "LAN")) {
    return { address: stableLanAddress(fid), mode: "LAN" };
  }
  if (isRoomAddress(clean) || /^NC1\./i.test(clean) ||
      (!clean && fallback === "ONLINE")) {
    return { address: stableAddressFor(fid), mode: "ONLINE" };
  }
  return null;
}

function randomJoinCode() {
  const bytes = new Uint8Array(JOIN_CODE_LENGTH);
  crypto.getRandomValues(bytes);
  let out = "";
  for (const b of bytes) out += JOIN_CODE_ALPHABET[b % JOIN_CODE_ALPHABET.length];
  return out;
}

function sanitizeName(name) {
  if (typeof name !== "string") return "";
  // Keep visible, printable characters only, then trim to 20 like the desktop game.
  let clean = "";
  for (const ch of name) {
    if (ch >= " " && ch !== "\u007f") clean += ch;
  }
  return clean.trim().slice(0, 20);
}

function tileKey(r, c) {
  return r + "," + c;
}

function parseTileKey(key) {
  const parts = String(key).split(",");
  return [parseInt(parts[0], 10), parseInt(parts[1], 10)];
}

function clampInt(value, min, max, fallback) {
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return Math.min(max, Math.max(min, Math.trunc(n)));
}

function nowSeconds() {
  return Math.floor(Date.now() / 1000);
}

function formatFriendTime(value) {
  const stamp = Number(value) || 0;
  if (stamp <= 0) return "not played";
  const age = Date.now() / 1000 - stamp;
  if (age < 86400) return "today";
  if (age < 604800) return "this week";
  const d = new Date(stamp * 1000);
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return String(d.getDate()).padStart(2, "0") + " " + months[d.getMonth()];
}

function friendModeLabel(mode) {
  if (mode === "ONLINE") return "Internet";
  if (mode === "LAN") return "Local Wi-Fi";
  return "Played";
}

/* ---------- player profile (saved in the browser) ---------- */

class PlayerProfile {
  constructor() {
    this.id = uuidHex();
    this.name = "Player";
    this.created = nowSeconds();
    this.stats = { games: 0, wins: 0, losses: 0 };
    this.friend_code = randomJoinCode();
    this.friends = [];
    if (!this.load()) this.save();
  }

  sanitizeName(name) {
    return sanitizeName(name);
  }

  normalizeFriend(entry) {
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) return null;
    const fid = String(entry.id || "").trim().slice(0, 64);
    const name = sanitizeName(entry.name);
    if (!fid || !name) return null;
    const saved = String(entry.address || "").trim().slice(0, MAX_ADDRESS_LENGTH);
    const mode = String(entry.mode || "").trim().toUpperCase();
    const resolved = friendAddressFor(fid, saved, FRIEND_MODES.includes(mode) ? mode : "");
    const last = clampInt(entry.last_played, 0, Number.MAX_SAFE_INTEGER, 0);
    return { id: fid, name, address: resolved.address, mode: resolved.mode, last_played: last };
  }

  load() {
    let data;
    try {
      const raw = localStorage.getItem(PROFILE_KEY);
      if (!raw) return false;
      data = JSON.parse(raw);
    } catch (err) {
      return false;
    }
    if (!data || typeof data !== "object" || Array.isArray(data)) return false;

    this.id = String(data.id || this.id);
    this.name = sanitizeName(data.name) || this.name;
    this.created = clampInt(data.created, 0, Number.MAX_SAFE_INTEGER, this.created);

    const stats = data.stats;
    if (stats && typeof stats === "object") {
      for (const key of ["games", "wins", "losses"]) {
        this.stats[key] = clampInt(stats[key], 0, Number.MAX_SAFE_INTEGER, 0);
      }
    }

    const code = String(data.friend_code || "").trim().toUpperCase();
    if (code.length === JOIN_CODE_LENGTH &&
        [...code].every((ch) => JOIN_CODE_ALPHABET.includes(ch))) {
      this.friend_code = code;
    }

    const seen = new Map();
    if (Array.isArray(data.friends)) {
      for (const entry of data.friends) {
        const friend = this.normalizeFriend(entry);
        if (friend) seen.set(friend.id, friend);
      }
    }
    this.friends = [...seen.values()];
    this.save();
    return true;
  }

  save() {
    const payload = {
      schema: PROFILE_SCHEMA,
      id: this.id,
      name: this.name,
      created: this.created,
      stats: { ...this.stats },
      friend_code: this.friend_code,
      friends: this.friends.map((friend) => ({ ...friend })),
    };
    try {
      localStorage.setItem(PROFILE_KEY, JSON.stringify(payload, null, 2));
      return true;
    } catch (err) {
      return false;
    }
  }

  getFriend(fid) {
    const id = String(fid || "").trim();
    if (!id) return null;
    return this.friends.find((friend) => friend.id === id) || null;
  }

  isFriend(fid) {
    return this.getFriend(fid) !== null;
  }

  addFriend(fid, name, address = "", mode = "") {
    const id = String(fid || "").trim().slice(0, 64);
    const cleanName = sanitizeName(name);
    if (!id || !cleanName) return false;
    let friend = this.getFriend(id);
    if (!friend) {
      friend = { id, name: cleanName, address: "", mode: "", last_played: 0 };
      this.friends.push(friend);
    }
    friend.name = cleanName;
    const addr = String(address || "").trim().slice(0, MAX_ADDRESS_LENGTH);
    if (addr) friend.address = addr;
    const cleanMode = String(mode || "").trim().toUpperCase();
    if (FRIEND_MODES.includes(cleanMode)) friend.mode = cleanMode;
    friend.last_played = nowSeconds();
    return this.save();
  }

  touchFriend(fid, name, address = null, mode = null) {
    const friend = this.getFriend(fid);
    if (!friend) return false;
    const cleanName = sanitizeName(name);
    if (cleanName) friend.name = cleanName;
    if (address) friend.address = String(address).trim().slice(0, MAX_ADDRESS_LENGTH);
    const cleanMode = String(mode || "").trim().toUpperCase();
    if (FRIEND_MODES.includes(cleanMode)) friend.mode = cleanMode;
    friend.last_played = nowSeconds();
    return this.save();
  }

  setFriendAddress(fid, address, mode = "") {
    const friend = this.getFriend(fid);
    if (!friend) return false;
    friend.address = String(address || "").trim().slice(0, MAX_ADDRESS_LENGTH);
    const cleanMode = String(mode || "").trim().toUpperCase();
    if (FRIEND_MODES.includes(cleanMode)) friend.mode = cleanMode;
    return this.save();
  }

  removeFriend(fid) {
    const id = String(fid || "").trim();
    const before = this.friends.length;
    this.friends = this.friends.filter((friend) => friend.id !== id);
    if (this.friends.length === before) return false;
    this.save();
    return true;
  }

  recordResult(outcome) {
    if (outcome !== "win" && outcome !== "loss") return;
    this.stats.games += 1;
    if (outcome === "win") this.stats.wins += 1;
    else this.stats.losses += 1;
    this.save();
  }

  get winRate() {
    if (!this.stats.games) return 0;
    return (100 * this.stats.wins) / this.stats.games;
  }

  networkInfo() {
    return {
      id: this.id,
      name: this.name,
      schema: PROFILE_SCHEMA,
      friend_code: this.friend_code,
    };
  }
}

/* ---------- power-ups ---------- */

const POWERUPS = {
  BOOST: { symbol: "\u26A1", color: "#facc15", desc: "Boost: Grants an extra turn immediately." },
  SHIELD: { symbol: "\u{1F6E1}\uFE0F", color: "#38bdf8", desc: "Shield: Blocks the next capture attempt." },
  PORTAL: { symbol: "\u{1F300}", color: "#e879f9", desc: "Portal: Teleports piece to a random open tile." },
  BOMB: { symbol: "\u{1F4A5}", color: "#fb923c", desc: "Bomb: Destroys adjacent enemy pieces on impact." },
};

const DIFFICULTY_CONFIG = {
  Easy: { depth: 1, randomness: 0.65, color: "#4ade80" },
  Medium: { depth: 2, randomness: 0.20, color: "#38bdf8" },
  Hard: { depth: 3, randomness: 0.05, color: "#facc15" },
  Insane: { depth: 5, randomness: 0.0, color: "#f43f5e" },
};

/* ---------- sound (Web Audio, same tones as the desktop build) ---------- */

const SoundFX = {
  muted: false,
  ctx: null,

  ensureContext() {
    if (!this.ctx) {
      const AudioCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtor) return null;
      try {
        this.ctx = new AudioCtor();
      } catch (err) {
        return null;
      }
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  },

  tone(freq, durMs, startAt) {
    const ctx = this.ctx;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    const dur = durMs / 1000;
    const start = startAt;
    osc.type = "square";
    osc.frequency.setValueAtTime(freq, start);
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(0.045, start + 0.005);
    gain.gain.setValueAtTime(0.045, Math.max(start + 0.006, start + dur - 0.012));
    gain.gain.exponentialRampToValueAtTime(0.0001, start + dur);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(start);
    osc.stop(start + dur + 0.02);
  },

  playSequence(notes) {
    const ctx = this.ensureContext();
    if (!ctx) return;
    let at = ctx.currentTime + 0.01;
    for (const [freq, dur] of notes) {
      this.tone(freq, dur, at);
      at += dur / 1000;
    }
  },

  play(effect) {
    if (this.muted) return;
    switch (effect) {
      case "move":
        this.playSequence([[440, 45]]);
        break;
      case "select":
        this.playSequence([[580, 30]]);
        break;
      case "capture":
        this.playSequence([[320, 55], [210, 75]]);
        break;
      case "shield_block":
        this.playSequence([[660, 50], [880, 70]]);
        break;
      case "king":
        this.playSequence([[523, 60], [659, 60], [784, 110]]);
        break;
      case "powerup":
        this.playSequence([[600, 45], [800, 45], [1050, 80]]);
        break;
      case "bomb":
        this.playSequence([[180, 80], [120, 120]]);
        break;
      case "chat":
        this.playSequence([[920, 40]]);
        break;
      case "win":
        this.playSequence([[523, 80], [659, 80], [784, 80], [1046, 80]]);
        break;
      case "lose":
        this.playSequence([[440, 95], [392, 95], [349, 95], [293, 95]]);
        break;
      default:
        break;
    }
  },
};
