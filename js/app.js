/* Neon Checkers - UI, gameplay and network glue.
   Port of the Tkinter application, running on HTML5 canvas and the browser. */

"use strict";

function $(id) {
  return document.getElementById(id);
}

async function copyText(text) {
  if (!text) return false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (err) {
    /* fall through to the legacy path */
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.top = "-1000px";
    document.body.appendChild(area);
    area.focus();
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  } catch (err) {
    return false;
  }
}

const App = {
  profile: null,
  sfx: SoundFX,

  mode: null,
  aiDifficulty: "Medium",
  isHost: false,
  myColor: "RED",
  aiColor: "BLUE",

  opponentName: "Opponent",
  opponentProfile: {},
  opponentAddress: "",
  lastOpponent: {},
  pendingRemoteAddress: "",
  pendingChallengeName: "",
  shareAddress: "",
  rejected: false,

  turn: "RED",
  board: createBoard(),
  tiles: new Map(),
  selected: null,
  chainPiece: null,
  validMoves: new Map(),
  gameOver: false,
  resultRecorded: false,
  aiTimer: null,
  connectTimer: null,

  discoveryOn: false,
  selectedHostAddress: "",
  selectedFriendId: null,
  friendsOpen: false,
  suppressClose: false,
  gameStarted: false,

  diffButtons: {},
  el: {},

  /* ---------------- startup ---------------- */

  init() {
    this.profile = new PlayerProfile();
    this.cacheElements();
    this.buildDifficultyButtons();
    this.buildPowerupList();
    this.bindEvents();
    this.renderLobby();
    this.startLocalDiscovery();
    this.refreshHostList();

    // A fresh lobby: stop any network state left from a reload.
    this.setShareText("Host an internet game to get an address", false);
    this.showStopHosting(false);
  },

  cacheElements() {
    const ids = [
      "lobbyScreen", "gameScreen", "friendsBtn", "soundBtn", "friendsBackdrop",
      "diffRow", "startAiBtn", "onlineHostBtn", "joinEntry", "joinBtn",       "shareEntry", "copyBtn",
      "nameEntry", "saveNameBtn", "profileStats", "profileId", "lastOpponentBtn",
      "localIpLabel", "hostList", "joinSelectedBtn", "refreshBtn", "lanHostBtn",
      "statusText", "stopHostBtn", "boardCanvas", "modeLabel", "turnLabel",
      "addFriendBtn", "eventLabel", "endChainBtn", "powerupList", "chatBox",
      "chatLog", "chatEntry", "sendChatBtn", "rematchBtn", "muteBtn", "backBtn",
      "friendsList", "friendDetails", "friendAddress", "saveAddressBtn",
      "challengeBtn", "removeFriendBtn", "closeFriendsBtn",
      "modalBackdrop", "modalTitle", "modalText", "modalButtons",
    ];
    for (const id of ids) this.el[id] = $(id);
  },

  bindEvents() {
    const el = this.el;

    el.soundBtn.addEventListener("click", () => this.toggleMute());
    el.muteBtn.addEventListener("click", () => this.toggleMute());
    el.friendsBtn.addEventListener("click", () => this.openFriends());
    el.startAiBtn.addEventListener("click", () => this.startSinglePlayer());
    el.onlineHostBtn.addEventListener("click", () => this.startOnlineHost());
    el.joinBtn.addEventListener("click", () => this.joinFromEntry());
    el.joinEntry.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        this.joinFromEntry();
      }
    });
    el.copyBtn.addEventListener("click", () => this.copyAddress());
    el.saveNameBtn.addEventListener("click", () => this.saveProfileName());
    el.nameEntry.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.saveProfileName();
      }
    });
    el.lastOpponentBtn.addEventListener("click", () => this.addLastOpponent());
    el.joinSelectedBtn.addEventListener("click", () => this.joinSelectedHost());
    el.refreshBtn.addEventListener("click", () => this.refreshHostList());
    el.lanHostBtn.addEventListener("click", () => this.startLanHost());
    el.stopHostBtn.addEventListener("click", () => this.cancelHosting());

    el.boardCanvas.addEventListener("click", (event) => this.onBoardClick(event));

    el.addFriendBtn.addEventListener("click", () => this.addCurrentOpponent());
    el.endChainBtn.addEventListener("click", () => this.endChainTurn());
    el.chatEntry.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.sendChatMessage();
      }
    });
    el.sendChatBtn.addEventListener("click", () => this.sendChatMessage());
    el.rematchBtn.addEventListener("click", () => this.requestRematch());
    el.backBtn.addEventListener("click", () => this.setupLobby());

    el.saveAddressBtn.addEventListener("click", () => this.saveFriendAddress());
    el.challengeBtn.addEventListener("click", () => this.challengeFriend());
    el.removeFriendBtn.addEventListener("click", () => this.removeSelectedFriend());
    el.closeFriendsBtn.addEventListener("click", () => this.closeFriends());
    el.friendsList.addEventListener("click", (event) => {
      const row = event.target.closest(".friend-row");
      if (!row) return;
      this.selectFriend(row.dataset.friendId);
    });
    el.friendsBackdrop.addEventListener("click", (event) => {
      if (event.target === el.friendsBackdrop) this.closeFriends();
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (!el.modalBackdrop.classList.contains("hidden")) return;
        if (this.friendsOpen) this.closeFriends();
      }
    });

    window.addEventListener("beforeunload", () => {
      Net.close();
    });
  },

  /* ---------------- screens and lobby ---------------- */

  showScreen(name) {
    this.el.lobbyScreen.classList.toggle("hidden", name !== "lobby");
    this.el.gameScreen.classList.toggle("hidden", name !== "game");
  },

  renderLobby() {
    const el = this.el;
    el.nameEntry.value = this.profile.name;
    this.updateProfileStatsLabel();
    el.profileId.textContent = "ID " + this.profile.id.slice(0, 8);
    this.refreshFriendsButton();
    this.refreshLastOpponentButton();
    this.updateSoundLabels();
    el.localIpLabel.textContent = "Your IP: " + (location.hostname || "127.0.0.1");
  },

  updateProfileStatsLabel() {
    const stats = this.profile.stats;
    this.el.profileStats.textContent =
      `${stats.games} games \u00B7 ${stats.wins} wins \u00B7 ` +
      `${stats.losses} losses \u00B7 ${Math.round(this.profile.winRate)}%`;
  },

  buildDifficultyButtons() {
    const row = this.el.diffRow;
    row.innerHTML = "";
    this.diffButtons = {};
    for (const level of Object.keys(DIFFICULTY_CONFIG)) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "diff-btn";
      btn.textContent = level.toUpperCase();
      btn.addEventListener("click", () => this.selectDifficulty(level));
      row.appendChild(btn);
      this.diffButtons[level] = btn;
    }
    this.selectDifficulty(this.aiDifficulty);
  },

  selectDifficulty(level) {
    this.aiDifficulty = level;
    for (const [name, btn] of Object.entries(this.diffButtons)) {
      if (name === level) {
        btn.style.background = DIFFICULTY_CONFIG[name].color;
        btn.style.color = "#0f172a";
      } else {
        btn.style.background = "#0f172a";
        btn.style.color = "#94a3b8";
      }
    }
  },

  buildPowerupList() {
    const host = this.el.powerupList;
    host.innerHTML = "";
    for (const info of Object.values(POWERUPS)) {
      const item = document.createElement("div");
      item.className = "powerup-item";
      item.style.color = info.color;
      item.textContent = `${info.symbol} ${info.desc}`;
      host.appendChild(item);
    }
  },

  updateSoundLabels() {
    this.el.soundBtn.textContent = SoundFX.muted ? "\u{1F507} Sound: OFF" : "\u{1F50A} Sound: ON";
    this.el.muteBtn.textContent = SoundFX.muted ? "\u{1F507} OFF" : "\u{1F50A} ON";
  },

  toggleMute() {
    SoundFX.muted = !SoundFX.muted;
    this.updateSoundLabels();
    if (!SoundFX.muted) SoundFX.play("select");
  },

  saveProfileName() {
    const name = sanitizeName(this.el.nameEntry.value);
    if (!name) {
      this.alertDialog("Profile Name", "Enter a name with at least one visible character.");
      return;
    }
    this.profile.name = name;
    this.el.nameEntry.value = name;
    const saved = this.profile.save();
    SoundFX.play("select");
    this.el.statusText.textContent = saved
      ? `Profile saved. You play as ${name}.`
      : "Name set for this session, but the profile could not be saved.";
  },

  setupLobby() {
    this.mode = null;
    this.pendingChallengeName = "";
    this.stopNetwork();
    this.closeFriends();
    this.showScreen("lobby");
    this.showStopHosting(false);
    this.renderLobby();
    this.refreshHostList();
    this.el.statusText.textContent = "Scanning Wi-Fi for local games...";
    this.startLocalDiscovery();
  },

  /* ---------------- local discovery ---------------- */

  startLocalDiscovery() {
    if (this.discoveryOn) return;
    if (!Net.startDiscovery(() => this.refreshHostList())) {
      this.el.statusText.textContent =
        "Local discovery is not available in this browser. Use internet play.";
      return;
    }
    this.discoveryOn = true;
  },

  refreshHostList() {
    const host = this.el.hostList;
    const hosts = Net.hosts();
    host.innerHTML = "";
    if (!hosts.length) {
      const empty = document.createElement("div");
      empty.className = "host-empty";
      empty.textContent = "No local hosts found.";
      host.appendChild(empty);
      return;
    }
    for (const entry of hosts) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "host-row" + (entry.address === this.selectedHostAddress ? " selected" : "");
      row.textContent = `${entry.name}  |  ${entry.id.slice(0, 12)}`;
      row.dataset.address = entry.address;
      row.addEventListener("click", () => {
        this.selectedHostAddress = entry.address;
        this.refreshHostList();
      });
      row.addEventListener("dblclick", () => {
        this.selectedHostAddress = entry.address;
        this.joinSelectedHost();
      });
      host.appendChild(row);
    }
  },

  joinSelectedHost() {
    if (this.hostingBlocked()) return;
    if (!this.selectedHostAddress) {
      this.alertDialog("Select Game", "Please click a hosted game from the list first.");
      return;
    }
    this.connectWithAddress(this.selectedHostAddress, "");
  },

  hostingBlocked() {
    if (this.isHost && (this.mode === "LAN" || this.mode === "ONLINE")) {
      this.alertDialog("Hosting",
        "You are hosting. Press STOP in the status bar first, then join a game.");
      return true;
    }
    return false;
  },

  /* ---------------- network setup ---------------- */

  setShareText(text, copyable) {
    this.shareAddress = copyable ? text : "";
    const entry = this.el.shareEntry;
    entry.value = text;
    entry.classList.toggle("muted-text", !copyable);
    this.el.copyBtn.disabled = !copyable;
  },

  async copyAddress() {
    if (!this.shareAddress) return;
    const ok = await copyText(this.shareAddress);
    SoundFX.play("select");
    this.el.statusText.textContent = ok
      ? "Copied the share code. Send it to your friend."
      : "Select the share code and copy it by hand.";
  },

  stopNetwork() {
    this.suppressClose = true;
    this.opponentProfile = {};
    this.opponentAddress = "";
    this.pendingRemoteAddress = "";
    this.clearConnectTimer();
    this.setShareText("Host an internet game to get an address", false);
    this.showStopHosting(false);
    Net.close();
    this.isHost = false;
    this.gameStarted = false;
    setTimeout(() => { this.suppressClose = false; }, 0);
  },

  showStopHosting(show) {
    this.el.stopHostBtn.classList.toggle("hidden", !show);
    for (const id of ["startAiBtn", "onlineHostBtn", "lanHostBtn"]) {
      this.el[id].disabled = show;
    }
  },

  cancelHosting() {
    SoundFX.play("select");
    this.setupLobby();
  },

  startLanHost() {
    SoundFX.play("select");
    this.stopNetwork();
    this.rejected = false;
    this.mode = "LAN";
    this.isHost = true;
    this.myColor = "RED";
    this.aiColor = "BLUE";
    this.opponentName = "Player 2";
    this.showStopHosting(true);

    try {
      const result = Net.hostLan(this.profile, {
        onOpen: (hello) => this.onHostHello(hello),
        onMessage: (msg) => this.handleNetworkMsg(msg),
        onClose: () => this.onPeerDisconnect(),
      });
      this.setShareText(result.address, true);
      this.el.statusText.textContent =
        `Hosting as ${this.profile.name} \u2014 Waiting for Player 2... ` +
        `Share ${result.address}, or pick this game under LOCAL WI-FI.`;
    } catch (err) {
      this.mode = null;
      this.isHost = false;
      this.showStopHosting(false);
      this.el.statusText.textContent = "Could not host a local game.";
      this.alertDialog("Host Error", err.message || String(err));
    }
  },

  startOnlineHost() {
    SoundFX.play("select");
    this.stopNetwork();
    this.rejected = false;
    this.mode = "ONLINE";
    this.isHost = true;
    this.myColor = "RED";
    this.aiColor = "BLUE";
    this.opponentName = "Player 2";
    this.gameStarted = false;
    this.showStopHosting(true);
    this.setShareText("Opening internet game...", false);
    this.el.statusText.textContent = "Opening an internet game. This can take a few seconds...";

    try {
      Net.hostRoom(this.profile.id, {
        onReady: () => {
          if (this.mode !== "ONLINE" || !this.isHost) return;
          const address = stableAddressFor(this.profile.id);
          this.setShareText(address, true);
          this.el.statusText.textContent =
            `Internet game open as ${this.profile.name}. Share ${address}. ` +
            "This address does not change. Waiting for Player 2...";
        },
        onOpen: () => {
          if (this.mode !== "ONLINE" || !this.isHost) return;
          this.el.statusText.textContent = "Friend connected. Starting the match...";
        },
        onMessage: (msg) => {
          if (this.mode !== "ONLINE" || !this.isHost) return;
          if (msg && msg.type === "HELLO") this.onHostHello(msg);
          else this.handleNetworkMsg(msg);
        },
        onClose: () => this.onPeerDisconnect(),
        onUnavailable: () => this.onInternetUnavailable(),
      });
    } catch (err) {
      this.mode = null;
      this.isHost = false;
      this.setShareText("Could not open an internet game", false);
      this.showStopHosting(false);
      this.el.statusText.textContent = "Could not open an internet game.";
      this.alertDialog("Internet Host", err.message || String(err));
    }
  },

  onInternetUnavailable() {
    if (this.mode !== "ONLINE") return;
    this.mode = null;
    this.isHost = false;
    this.gameStarted = false;
    this.setShareText("Internet play is unavailable", false);
    this.showStopHosting(false);
    this.el.statusText.textContent = "Internet play is unavailable. Check your internet connection.";
    this.alertDialog("Internet Play",
      "Could not reach the internet game service. Check your internet connection, then try again.");
  },

  async startGuestFlow(kind, target, challengeName) {
    this.stopNetwork();
    this.rejected = false;
    this.mode = kind;
    this.isHost = false;
    this.myColor = "BLUE";
    this.aiColor = "RED";
    this.opponentName = "Host";
    this.gameStarted = false;
    this.pendingChallengeName = challengeName || "";
    this.showStopHosting(false);
    this.setShareText("Waiting for the host...", false);

    if (kind === "LAN") {
      this.pendingRemoteAddress = LAN_PREFIX + target;
      this.el.statusText.textContent = `Connecting to local host...`;
      try {
        Net.joinLan(target, this.profile, {
          onMessage: (msg) => this.handleNetworkMsg(msg),
          onClose: () => this.onPeerDisconnect(),
        });
      } catch (err) {
        this.joinFailed(err.message || String(err), challengeName);
        return;
      }
      this.connectTimer = setTimeout(() => {
        this.connectTimer = null;
        if (this.mode === "LAN" && !this.gameStarted) {
          Net.close();
          this.mode = null;
          this.joinFailed("Could not reach that local host.", challengeName);
          this.el.statusText.textContent = "Connection failed.";
        }
      }, 5000);
      return;
    }

    this.pendingRemoteAddress = stableAddressFor(target);
    this.el.statusText.textContent = "Connecting to your friend...";
    try {
      await Net.joinRoom(target, {
        onReady: () => {
          if (this.mode !== "ONLINE") return;
          this.el.statusText.textContent =
            "Waiting for your friend to answer. Keep this page open.";
        },
        onOpen: () => {
          if (this.mode !== "ONLINE") return;
          Net.send({ type: "HELLO", profile: this.profile.networkInfo() });
        },
        onMessage: (msg) => this.handleNetworkMsg(msg),
        onClose: () => this.onPeerDisconnect(),
        onUnavailable: () => {
          if (this.mode !== "ONLINE") return;
          this.mode = null;
          this.joinFailed("Internet play is unavailable. Check your internet connection.", challengeName);
        },
        onTimeout: () => {
          if (this.mode !== "ONLINE") return;
          this.mode = null;
          this.joinFailed("Nobody answered at that address.", challengeName);
        },
      });
    } catch (err) {
      this.mode = null;
      this.el.statusText.textContent = "That share address did not work.";
      this.alertDialog("Join Failed", err.message || "That share address is not valid.");
    }
  },

  joinFailed(message, challenge) {
    this.pendingChallengeName = "";
    if (challenge) {
      this.el.statusText.textContent =
        `Could not reach ${challenge}. Ask them to host and share an address.`;
      this.alertDialog("Challenge Failed",
        `Could not reach ${challenge}. Ask them to host a game, then try again.`);
    } else {
      this.el.statusText.textContent = "Connection failed.";
      this.alertDialog("Connection Error", message);
    }
  },

  joinFromEntry() {
    if (this.hostingBlocked()) return;
    const raw = this.el.joinEntry.value.trim();
    const clean = raw.replace(/\s+/g, "");
    if (!clean) {
      this.alertDialog("Join Address",
        "Paste your friend's share address, like NCF#...");
      return;
    }
    const ok = isSharingCode(clean) || /^lan[0-9a-f]{10}$/i.test(clean);
    if (!ok) {
      this.alertDialog("Join Address",
        "Paste your friend's share address, like NCF#...");
      return;
    }
    this.el.joinEntry.value = "";
    this.connectWithAddress(clean, this.pendingChallengeName);
  },

  connectWithAddress(address, challengeName) {
    SoundFX.play("select");
    const clean = String(address || "").replace(/\s+/g, "");
    if (isLanCode(clean)) {
      const hostId = clean.split("#")[1] || "";
      if (!hostId) {
        this.alertDialog("Join Address", "That local host code is not complete.");
        return;
      }
      this.startGuestFlow("LAN", hostId, challengeName);
    } else if (isRoomAddress(clean)) {
      this.startGuestFlow("ONLINE", clean.slice(ROOM_PREFIX.length), challengeName);
    } else if (/^lan[0-9a-f]{10}$/i.test(clean)) {
      this.startGuestFlow("LAN", clean, challengeName);
    } else if (/^NCF#/i.test(clean)) {
      this.alertDialog("Join Address",
        "That share address is not complete. Ask your friend to copy it again.");
    } else {
      this.alertDialog("Join Address",
        "Paste your friend's share address, like NCF#...");
    }
  },

  onPeerDisconnect() {
    if (this.suppressClose) return;
    if (this.mode !== "LAN" && this.mode !== "ONLINE") return;
    this.clearConnectTimer();
    if (!this.gameStarted) {
      this.el.statusText.textContent = "Connection failed.";
      this.mode = null;
      this.gameStarted = false;
      this.showStopHosting(false);
      return;
    }
    this.showDialog("Disconnected", "Opponent disconnected.",
      [{ label: "OK", value: true, variant: "grey" }])
      .then(() => this.setupLobby());
  },

  onHostHello(hello) {
    if (!hello || hello.type !== "HELLO") return;
    if (this.mode !== "LAN" && this.mode !== "ONLINE") return;

    if (this.gameStarted) return;
    const info = hello.profile && typeof hello.profile === "object" ? hello.profile : {};
    const fid = String(info.id || "").trim();
    this.opponentName = sanitizeName(info.name) || "Player 2";
    this.opponentProfile = info;
    this.opponentAddress = fid
      ? (this.mode === "LAN" ? stableLanAddress(fid) : stableAddressFor(fid))
      : "";
    Net.stopBeacon();
    this.gameStarted = true;
    this.rememberLastOpponent();
    this.noteKnownFriend();

    this.initGameState();
    this.netSend({
      type: "INIT",
      board: this.board,
      tiles: this.tilesToWire(),
      turn: this.turn,
      profile: this.profile.networkInfo(),
    });
    this.buildGameUI();
    this.appendChat("SYSTEM", `${this.opponentName} connected!`);
  },

  clearConnectTimer() {
    if (this.connectTimer) {
      clearTimeout(this.connectTimer);
      this.connectTimer = null;
    }
  },

  netSend(payload) {
    Net.send(payload);
  },

  tilesToWire() {
    const out = {};
    for (const [key, value] of this.tiles) out[key] = value;
    return out;
  },

  tilesFromWire(wire) {
    const out = new Map();
    if (wire && typeof wire === "object") {
      for (const [key, value] of Object.entries(wire)) out.set(key, value);
    }
    return out;
  },

  handleNetworkMsg(msg) {
    if (!msg || typeof msg !== "object") return;
    const mtype = msg.type;

    if (mtype === "REJECT") {
      this.rejected = true;
      let reason = msg.reason || "The host did not accept the connection.";
      if (this.pendingChallengeName) {
        reason += ` The saved address for ${this.pendingChallengeName} may be out of date.`;
      }
      this.pendingChallengeName = "";
      this.alertDialog("Join Failed", reason);
      this.setupLobby();
      return;
    }

    if (mtype === "INIT") {
      this.board = msg.board;
      this.tiles = this.tilesFromWire(msg.tiles);
      this.turn = msg.turn === "BLUE" ? "BLUE" : "RED";
      const info = msg.profile && typeof msg.profile === "object" ? msg.profile : {};
      const fid = String(info.id || "").trim();
      this.opponentProfile = info;
      this.opponentAddress = fid
        ? (this.mode === "LAN" ? stableLanAddress(fid) : stableAddressFor(fid))
        : (this.pendingRemoteAddress || "");
      this.pendingRemoteAddress = "";
      this.pendingChallengeName = "";
      this.opponentName = sanitizeName(info.name) || "Host";
      this.selected = null;
      this.chainPiece = null;
      this.validMoves = new Map();
      this.gameOver = false;
      this.resultRecorded = false;
      this.gameStarted = true;
      this.clearConnectTimer();
      this.rememberLastOpponent();
      this.noteKnownFriend();
      this.buildGameUI();
      this.appendChat("SYSTEM", `Connected to ${this.opponentName}!`);
      return;
    }

    if (mtype === "SYNC") {
      this.board = msg.board;
      this.tiles = this.tilesFromWire(msg.tiles);
      this.turn = msg.turn === "BLUE" ? "BLUE" : "RED";
      this.chainPiece = Array.isArray(msg.chain_piece) ? msg.chain_piece : null;
      this.selected = null;
      this.validMoves = new Map();
      if (msg.sfx) SoundFX.play(msg.sfx);
      this.drawBoard();
      this.updateStatus(msg.event || "");
      this.checkWinner();
      return;
    }

    if (mtype === "CHAT") {
      const sender = msg.sender || "OPPONENT";
      const text = String(msg.text || "");
      SoundFX.play("chat");
      this.appendChat(sender, text);
      return;
    }

    if (mtype === "REMATCH_REQ") {
      this.confirmDialog("Rematch Request", "Opponent wants a rematch! Accept?")
        .then((accepted) => {
          if (!accepted) return;
          this.initGameState();
          this.netSend({
            type: "REMATCH_START",
            board: this.board,
            tiles: this.tilesToWire(),
            turn: this.turn,
          });
          this.resetLocalBoardView("Rematch started!");
          this.appendChat("SYSTEM", "Rematch started!");
        });
      return;
    }

    if (mtype === "REMATCH_START") {
      this.board = msg.board;
      this.tiles = this.tilesFromWire(msg.tiles);
      this.turn = msg.turn === "BLUE" ? "BLUE" : "RED";
      this.resetLocalBoardView("Rematch started!");
      this.appendChat("SYSTEM", "Rematch accepted!");
    }
  },

  rememberLastOpponent() {
    const info = this.opponentProfile || {};
    const fid = String(info.id || "").trim();
    if (!fid) return;
    this.lastOpponent = {
      id: fid,
      name: this.opponentName || "Opponent",
      address: this.opponentAddress || "",
      mode: this.mode === "LAN" || this.mode === "ONLINE" ? this.mode : "",
    };
  },

  noteKnownFriend() {
    const info = this.opponentProfile || {};
    const fid = String(info.id || "").trim();
    if (!fid || !this.profile.isFriend(fid)) return;
    if (this.opponentAddress) {
      this.profile.touchFriend(fid, this.opponentName, this.opponentAddress, this.mode);
    } else {
      this.profile.touchFriend(fid, this.opponentName);
    }
  },

  /* ---------------- single player ---------------- */

  chooseRandomAiColors() {
    this.myColor = Math.random() < 0.5 ? "RED" : "BLUE";
    this.aiColor = this.myColor === "BLUE" ? "RED" : "BLUE";
  },

  aiSideMessage(myColor) {
    if (myColor === "RED") return "You are RED and you move first.";
    return "You are BLUE and you move second. The AI starts.";
  },

  refreshAiRoleDisplay() {
    this.updateModeLabel();
  },

  startSinglePlayer() {
    SoundFX.play("select");
    this.stopNetwork();
    this.mode = "AI";
    this.chooseRandomAiColors();
    this.initGameState();
    this.gameStarted = true;
    this.buildGameUI();
    this.updateStatus(
      `Single Player (${this.aiDifficulty} AI) started! ${this.aiSideMessage(this.myColor)}`
    );
    this.scheduleAiTurn(700);
  },

  scheduleAiTurn(delay = null) {
    if (this.aiTimer) {
      clearTimeout(this.aiTimer);
      this.aiTimer = null;
    }
    if (this.mode !== "AI" || this.gameOver || this.turn !== this.aiColor) return;
    const wait = delay === null
      ? (this.aiDifficulty === "Easy" || this.aiDifficulty === "Medium" ? 380 : 450)
      : delay;
    this.aiTimer = setTimeout(() => {
      this.aiTimer = null;
      this.aiTakeTurn();
    }, wait);
  },

  aiTakeTurn() {
    if (this.mode !== "AI" || this.gameOver || this.turn !== this.aiColor) return;

    const moves = getAllMovesForColor(this.board, this.aiColor, this.chainPiece);
    if (!moves.length) {
      this.gameOver = true;
      SoundFX.play("win");
      this.recordGameResult("win");
      this.updateStatus("AI has no moves left! YOU WIN!");
      this.alertDialog("Victory", "AI has no moves left! YOU WIN!");
      return;
    }

    const chosen = chooseAiMove(this, this.aiDifficulty, this.aiColor, this.chainPiece);
    this.executeMove(chosen[0], chosen[1], chosen[2]);
  },

  initGameState() {
    this.board = createBoard();
    this.tiles = new Map();
    this.turn = "RED";
    this.selected = null;
    this.chainPiece = null;
    this.validMoves = new Map();
    this.gameOver = false;
    this.resultRecorded = false;
    spawnPowerups(this, 6);
  },

  /* ---------------- game screen ---------------- */

  buildGameUI() {
    this.showScreen("game");
    this.el.chatLog.innerHTML = "";
    this.el.chatEntry.value = "";
    this.el.chatBox.classList.toggle(
      "hidden", !(this.mode === "LAN" || this.mode === "ONLINE")
    );
    this.el.eventLabel.textContent = "Match started!";
    this.updateModeLabel();
    this.updateFriendButton();
    this.drawBoard();
    this.updateStatus("Match started!");
  },

  updateModeLabel() {
    let text;
    if (this.mode === "AI") {
      text = `VS AI (${this.aiDifficulty.toUpperCase()}) \u00B7 YOU: ${this.myColor}`;
    } else if (this.mode === "ONLINE") {
      text = `ONLINE // ${this.myColor} vs ${this.opponentName}`;
    } else {
      text = `LAN // ${this.myColor} vs ${this.opponentName}`;
    }
    this.el.modeLabel.textContent = text;
    this.el.modeLabel.style.color = this.myColor === "RED" ? "#fb7185" : "#38bdf8";
    this.updateFriendButton();
  },

  updateFriendButton() {
    const btn = this.el.addFriendBtn;
    const fid = String((this.opponentProfile || {}).id || "").trim();
    const network = this.mode === "LAN" || this.mode === "ONLINE";
    if (!network || !fid) {
      btn.classList.add("hidden");
      return;
    }
    btn.classList.remove("hidden");
    if (this.profile.isFriend(fid)) {
      btn.textContent = "FRIEND";
      btn.disabled = true;
      btn.classList.add("grey");
    } else {
      btn.textContent = "ADD FRIEND";
      btn.disabled = false;
      btn.classList.remove("grey");
    }
  },

  addCurrentOpponent() {
    if (this.mode !== "LAN" && this.mode !== "ONLINE") return;
    const info = this.opponentProfile || {};
    const fid = String(info.id || "").trim();
    if (!fid) {
      this.alertDialog("Friends",
        "This opponent has no profile ID, so the friend cannot be saved.");
      return;
    }
    const name = this.opponentName || "Opponent";
    const address = this.opponentAddress || stableAddressFor(fid);
    if (!this.profile.addFriend(fid, name, address, this.mode)) {
      this.alertDialog("Friends", "Could not save your friend list.");
      return;
    }
    this.updateFriendButton();
    this.appendChat("SYSTEM", `Added ${name} to friends.`);
    SoundFX.play("select");
    this.refreshFriendsButton();
  },

  refreshFriendsButton() {
    const count = this.profile.friends.length;
    this.el.friendsBtn.textContent = count ? `FRIENDS (${count})` : "FRIENDS";
  },

  refreshLastOpponentButton() {
    const btn = this.el.lastOpponentBtn;
    const last = this.lastOpponent || {};
    const lastId = String(last.id || "");
    if (!lastId) {
      btn.classList.add("hidden");
      return;
    }
    btn.classList.remove("hidden");
    if (this.profile.isFriend(lastId)) {
      btn.textContent = "FRIEND";
      btn.disabled = true;
      btn.classList.add("grey");
    } else {
      btn.textContent = `ADD ${last.name || "LAST OPPONENT"}`;
      btn.disabled = false;
      btn.classList.remove("grey");
    }
  },

  addLastOpponent() {
    const last = this.lastOpponent || {};
    const fid = String(last.id || "").trim();
    if (!fid) return;
    const name = last.name || "Opponent";
    if (!this.profile.isFriend(fid)) {
      const address = last.address || stableAddressFor(fid);
      if (!this.profile.addFriend(fid, name, address, last.mode || "")) {
        this.alertDialog("Friends", "Could not save your friend list.");
        return;
      }
    }
    this.refreshLastOpponentButton();
    this.refreshFriendsButton();
    this.el.statusText.textContent =
      `Added ${name} to friends. Open FRIENDS to challenge them.`;
  },

  drawBoard() {
    const canvas = this.el.boardCanvas;
    const ctx = canvas.getContext("2d");
    const size = BOARD_SIZE * TILE_SIZE;
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(0, 0, size, size);

    for (let r = 0; r < BOARD_SIZE; r += 1) {
      for (let c = 0; c < BOARD_SIZE; c += 1) {
        const dr = this.myColor === "RED" ? r : BOARD_SIZE - 1 - r;
        const dc = this.myColor === "RED" ? c : BOARD_SIZE - 1 - c;

        const x1 = dc * TILE_SIZE;
        const y1 = dr * TILE_SIZE;
        const cx = x1 + TILE_SIZE / 2;
        const cy = y1 + TILE_SIZE / 2;

        const isDark = (r + c) % 2 === 1;
        let bg = isDark ? "#1e293b" : "#0f172a";
        let outline = "#334155";
        let width = 1;
        let moveKind = null;

        const key = tileKey(r, c);
        if ((this.selected && this.selected[0] === r && this.selected[1] === c) ||
            (this.chainPiece && this.chainPiece[0] === r && this.chainPiece[1] === c)) {
          bg = "#334155";
          outline = "#38bdf8";
          width = 2;
        } else if (this.validMoves.has(key)) {
          if (this.validMoves.get(key) !== null) {
            bg = "#7f1d1d";
            outline = "#fb923c";
            width = 2;
            moveKind = "CAPTURE";
          } else {
            bg = "#065f46";
            outline = "#34d399";
            width = 2;
            moveKind = "MOVE";
          }
        }

        ctx.fillStyle = bg;
        ctx.fillRect(x1, y1, TILE_SIZE, TILE_SIZE);

        ctx.strokeStyle = outline;
        ctx.lineWidth = width;
        const inset = width / 2;
        ctx.strokeRect(x1 + inset, y1 + inset, TILE_SIZE - width, TILE_SIZE - width);

        if (moveKind === "MOVE" && !this.tiles.has(key)) {
          ctx.beginPath();
          ctx.arc(cx, cy, 6, 0, Math.PI * 2);
          ctx.fillStyle = "#34d399";
          ctx.fill();
        } else if (moveKind === "CAPTURE" && !this.tiles.has(key)) {
          ctx.beginPath();
          ctx.arc(cx, cy, 9, 0, Math.PI * 2);
          ctx.strokeStyle = "#fb923c";
          ctx.lineWidth = 2;
          ctx.setLineDash([3, 2]);
          ctx.stroke();
          ctx.setLineDash([]);
        }

        if (this.tiles.has(key)) {
          this.drawCenteredPowerup(ctx, cx, cy, this.tiles.get(key));
        }

        const piece = this.board[r][c];
        if (piece) {
          const pad = 12;
          const fill = piece.color === "RED" ? "#e11d48" : "#0284c7";
          const pieceOutline = piece.shield
            ? "#38bdf8"
            : (piece.color === "RED" ? "#fda4af" : "#7dd3fc");
          const pieceWidth = piece.shield ? 4 : 2;

          ctx.beginPath();
          ctx.arc(cx, cy, (TILE_SIZE - pad * 2) / 2, 0, Math.PI * 2);
          ctx.fillStyle = fill;
          ctx.fill();
          ctx.strokeStyle = pieceOutline;
          ctx.lineWidth = pieceWidth;
          ctx.stroke();

          if (piece.king) {
            ctx.font = '18px "Segoe UI Emoji", "Apple Color Emoji", sans-serif';
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillStyle = "#facc15";
            ctx.fillText("\u{1F451}", cx, cy + 1);
          } else if (piece.shield) {
            this.drawShieldBadge(ctx, cx, cy, 11, "#38bdf8", "#ffffff");
          }
        }
      }
    }
  },

  drawShieldBadge(ctx, cx, cy, radius, fill, outline) {
    const w = radius * 0.85;
    const topY = cy - radius * 0.9;
    const midY = cy + radius * 0.05;
    const botY = cy + radius * 0.95;
    ctx.beginPath();
    ctx.moveTo(cx - w, topY);
    ctx.lineTo(cx, topY - radius * 0.15);
    ctx.lineTo(cx + w, topY);
    ctx.lineTo(cx + w, midY);
    ctx.lineTo(cx, botY);
    ctx.lineTo(cx - w, midY);
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.strokeStyle = outline;
    ctx.lineWidth = 2;
    ctx.stroke();
  },

  drawCenteredPowerup(ctx, cx, cy, ptype) {
    const info = POWERUPS[ptype] || POWERUPS.BOOST;
    ctx.beginPath();
    ctx.arc(cx, cy, 20, 0, Math.PI * 2);
    ctx.strokeStyle = info.color;
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 3]);
    ctx.stroke();
    ctx.setLineDash([]);

    if (ptype === "SHIELD") {
      this.drawShieldBadge(ctx, cx, cy, 14, "#0284c7", "#38bdf8");
    } else {
      ctx.font = '19px "Segoe UI Emoji", "Apple Color Emoji", sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = info.color;
      ctx.fillText(info.symbol, cx, cy + 1);
    }
  },

  updateStatus(eventText = "") {
    const el = this.el;
    const chainAllowed = !this.gameOver && this.turn === this.myColor && this.chainPiece;
    el.endChainBtn.classList.toggle("hidden", !chainAllowed);

    if (this.gameOver) {
      el.turnLabel.textContent = "\u{1F3C1} MATCH FINISHED";
      el.turnLabel.style.color = "#38bdf8";
    } else if (this.turn === this.myColor) {
      if (this.chainPiece) {
        el.turnLabel.textContent = "\u{1F525} MULTI-JUMP (OPTIONAL)";
        el.turnLabel.style.color = "#fb923c";
      } else {
        el.turnLabel.textContent = "\u25B6 YOUR TURN";
        el.turnLabel.style.color = "#4ade80";
      }
    } else if (this.mode === "AI") {
      el.turnLabel.textContent = `\u{1F916} AI (${this.aiDifficulty})...`;
      el.turnLabel.style.color = "#facc15";
    } else {
      el.turnLabel.textContent = "\u23F3 OPPONENT'S TURN";
      el.turnLabel.style.color = "#facc15";
    }

    if (eventText) el.eventLabel.textContent = eventText;
  },

  /* ---------------- input ---------------- */

  onBoardClick(event) {
    if (this.gameOver || this.turn !== this.myColor) return;

    const canvas = this.el.boardCanvas;
    const rect = canvas.getBoundingClientRect();
    const x = (event.clientX - rect.left) * (BOARD_SIZE * TILE_SIZE) / rect.width;
    const y = (event.clientY - rect.top) * (BOARD_SIZE * TILE_SIZE) / rect.height;
    const dc = Math.floor(x / TILE_SIZE);
    const dr = Math.floor(y / TILE_SIZE);
    const r = this.myColor === "RED" ? dr : BOARD_SIZE - 1 - dr;
    const c = this.myColor === "RED" ? dc : BOARD_SIZE - 1 - dc;

    if (!inBounds(r, c)) return;
    const key = tileKey(r, c);

    if (this.validMoves.has(key)) {
      this.executeMove(this.selected, [r, c], this.validMoves.get(key));
      return;
    }

    if (this.chainPiece) {
      if (this.chainPiece[0] === r && this.chainPiece[1] === c) this.endChainTurn();
      return;
    }

    const piece = this.board[r][c];
    if (piece && piece.color === this.myColor) {
      SoundFX.play("select");
      this.selected = [r, c];
      this.validMoves = getValidMoves(this, r, c);
      this.drawBoard();
    }
  },

  endChainTurn() {
    if (this.gameOver || this.turn !== this.myColor || !this.chainPiece) return;
    SoundFX.play("select");
    this.chainPiece = null;
    this.selected = null;
    this.validMoves = new Map();
    this.turn = this.turn === "RED" ? "BLUE" : "RED";
    const eventMsg = `${this.myColor} ended multi-jump chain.`;
    this.drawBoard();
    this.updateStatus(eventMsg);

    if (this.mode === "LAN" || this.mode === "ONLINE") {
      this.netSend({
        type: "SYNC",
        board: this.board,
        tiles: this.tilesToWire(),
        turn: this.turn,
        chain_piece: null,
        event: eventMsg,
        sfx: "select",
      });
    }
    this.scheduleAiTurn();
  },

  executeMove(start, end, captured) {
    const [sr, sc] = start;
    let [er, ec] = end;
    const activeColor = this.turn;
    const piece = this.board[sr][sc];
    this.board[sr][sc] = null;
    this.board[er][ec] = piece;

    let eventMsg = `${activeColor} moved to (${er}, ${ec}).`;
    let sfxToPlay = "move";
    let wasCapture = false;
    let shieldBlocked = false;

    if (captured) {
      const [cr, cc] = captured;
      const target = this.board[cr][cc];
      if (target && target.shield) {
        target.shield = false;
        this.board[er][ec] = null;
        this.board[sr][sc] = piece;
        er = sr;
        ec = sc;
        shieldBlocked = true;
        sfxToPlay = "shield_block";
        eventMsg = `\u{1F6E1}\uFE0F ${target.color}'s Shield blocked the capture!`;
      } else {
        this.board[cr][cc] = null;
        wasCapture = true;
        sfxToPlay = "capture";
        eventMsg = `\u2694\uFE0F ${activeColor} captured a piece!`;
      }
    }

    if ((piece.color === "RED" && er === 0) ||
        (piece.color === "BLUE" && er === BOARD_SIZE - 1)) {
      if (!piece.king) {
        piece.king = true;
        sfxToPlay = "king";
        eventMsg += " \u{1F451} Crowned King!";
      }
    }

    let extraTurn = false;
    let teleported = false;
    const landedKey = tileKey(er, ec);

    if (this.tiles.has(landedKey)) {
      const ptype = this.tiles.get(landedKey);
      this.tiles.delete(landedKey);
      if (ptype === "BOOST") {
        extraTurn = true;
        sfxToPlay = "powerup";
        eventMsg = "\u26A1 BOOST! Bonus turn granted!";
      } else if (ptype === "SHIELD") {
        piece.shield = true;
        sfxToPlay = "powerup";
        eventMsg = "\u{1F6E1}\uFE0F SHIELD! Piece is now protected!";
      } else if (ptype === "PORTAL") {
        const openCells = [];
        for (let r = 0; r < BOARD_SIZE; r += 1) {
          for (let c = 0; c < BOARD_SIZE; c += 1) {
            if ((r + c) % 2 === 1 && !this.board[r][c]) openCells.push([r, c]);
          }
        }
        if (openCells.length) {
          const [nr, nc] = openCells[Math.floor(Math.random() * openCells.length)];
          this.board[er][ec] = null;
          this.board[nr][nc] = piece;
          er = nr;
          ec = nc;
          teleported = true;
          sfxToPlay = "powerup";
          eventMsg = `\u{1F300} PORTAL! Teleported to (${nr}, ${nc})!`;
        }
      } else if (ptype === "BOMB") {
        let blasted = 0;
        for (let dr = -1; dr <= 1; dr += 1) {
          for (let dc = -1; dc <= 1; dc += 1) {
            const br = er + dr;
            const bc = ec + dc;
            if (!inBounds(br, bc)) continue;
            const adj = this.board[br][bc];
            if (adj && adj.color !== activeColor) {
              if (adj.shield) adj.shield = false;
              else {
                this.board[br][bc] = null;
                blasted += 1;
              }
            }
          }
        }
        sfxToPlay = "bomb";
        eventMsg = `\u{1F4A5} BOMB! Eliminated ${blasted} adjacent enemy piece(s)!`;
      }
    }

    if (this.tiles.size < 3) this.spawnPowerups(2);

    let nextJumps = new Map();
    if (wasCapture && !shieldBlocked && !teleported) {
      nextJumps = getValidMoves(this, er, ec, true);
    }

    if (nextJumps.size) {
      this.chainPiece = [er, ec];
      this.selected = [er, ec];
      this.validMoves = nextJumps;
      eventMsg += " \u{1F525} Multi-jump available (or end turn).";
    } else {
      this.chainPiece = null;
      this.selected = null;
      this.validMoves = new Map();
      if (!extraTurn) this.turn = this.turn === "RED" ? "BLUE" : "RED";
    }

    SoundFX.play(sfxToPlay);
    this.drawBoard();
    this.updateStatus(eventMsg);

    if (this.mode === "LAN" || this.mode === "ONLINE") {
      this.netSend({
        type: "SYNC",
        board: this.board,
        tiles: this.tilesToWire(),
        turn: this.turn,
        chain_piece: this.chainPiece ? [this.chainPiece[0], this.chainPiece[1]] : null,
        event: eventMsg,
        sfx: sfxToPlay,
      });
    }

    if (this.checkWinner()) return;
    this.scheduleAiTurn();
  },

  spawnPowerups(count) {
    spawnPowerups(this, count);
  },

  checkWinner() {
    let redCount = 0;
    let blueCount = 0;
    for (const row of this.board) {
      for (const piece of row) {
        if (!piece) continue;
        if (piece.color === "RED") redCount += 1;
        else if (piece.color === "BLUE") blueCount += 1;
      }
    }

    if (redCount === 0) {
      this.gameOver = true;
      let winner;
      if (this.mode === "AI") {
        winner = this.myColor === "BLUE" ? "YOU (BLUE)" : `AI (${this.aiDifficulty})`;
      } else {
        winner = "BLUE";
      }
      SoundFX.play(this.myColor === "RED" ? "lose" : "win");
      this.recordGameResult(this.myColor === "RED" ? "loss" : "win");
      this.updateStatus(`${winner} WINS THE MATCH!`);
      this.alertDialog("Game Over", `${winner} WINS THE MATCH!`);
      return true;
    }

    if (blueCount === 0) {
      this.gameOver = true;
      let winner;
      if (this.mode === "AI") {
        winner = this.myColor === "RED" ? "YOU (RED)" : `AI (${this.aiDifficulty})`;
      } else {
        winner = "RED";
      }
      SoundFX.play(this.myColor === "RED" ? "win" : "lose");
      this.recordGameResult(this.myColor === "RED" ? "win" : "loss");
      this.updateStatus(`${winner} WINS THE MATCH!`);
      this.alertDialog("Game Over", `${winner} WINS THE MATCH!`);
      return true;
    }
    return false;
  },

  recordGameResult(outcome) {
    if (this.resultRecorded) return;
    this.resultRecorded = true;
    this.profile.recordResult(outcome);
    this.updateProfileStatsLabel();
  },

  /* ---------------- rematch ---------------- */

  requestRematch() {
    SoundFX.play("select");
    if (this.mode === "AI") {
      this.chooseRandomAiColors();
      this.initGameState();
      this.refreshAiRoleDisplay();
      this.resetLocalBoardView(
        `Rematch vs ${this.aiDifficulty} AI started! ${this.aiSideMessage(this.myColor)}`
      );
      this.scheduleAiTurn(700);
    } else if (this.mode === "LAN" || this.mode === "ONLINE") {
      this.netSend({ type: "REMATCH_REQ" });
      this.updateStatus("Rematch request sent to opponent...");
      this.appendChat("SYSTEM", "Sent rematch request...");
    }
  },

  resetLocalBoardView(statusMsg) {
    this.selected = null;
    this.chainPiece = null;
    this.validMoves = new Map();
    this.gameOver = false;
    this.resultRecorded = false;
    this.drawBoard();
    this.updateStatus(statusMsg);
  },

  /* ---------------- chat ---------------- */

  appendChat(sender, text) {
    if (!this.el.chatBox || this.el.chatBox.classList.contains("hidden")) return;
    const line = document.createElement("div");
    const tag = document.createElement("span");
    const tagName = sender === "RED" || sender === "BLUE" ? sender : "SYSTEM";
    tag.className = "sender-" + tagName;
    tag.textContent = `[${sender}] `;
    const body = document.createElement("span");
    body.className = "chat-text";
    body.textContent = text;
    line.appendChild(tag);
    line.appendChild(body);
    this.el.chatLog.appendChild(line);
    this.el.chatLog.scrollTop = this.el.chatLog.scrollHeight;
  },

  sendChatMessage() {
    const text = this.el.chatEntry.value.trim();
    if (!text) return;
    this.el.chatEntry.value = "";
    this.appendChat(this.myColor, text);
    this.netSend({ type: "CHAT", sender: this.myColor, text });
  },

  /* ---------------- friends window ---------------- */

  openFriends() {
    this.el.friendsBackdrop.classList.remove("hidden");
    this.friendsOpen = true;
    this.refreshFriendsList();
    this.el.closeFriendsBtn.focus();
  },

  closeFriends() {
    this.el.friendsBackdrop.classList.add("hidden");
    this.friendsOpen = false;
    this.el.friendAddress.value = "";
  },

  refreshFriendsList() {
    const list = this.el.friendsList;
    list.innerHTML = "";
    const friends = [...this.profile.friends].sort(
      (a, b) => (Number(b.last_played) || 0) - (Number(a.last_played) || 0)
    );

    if (!friends.length) {
      const empty = document.createElement("div");
      empty.className = "friends-empty";
      empty.textContent = "No friends yet. Play a network game, then press ADD FRIEND during the match.";
      list.appendChild(empty);
      this.el.friendDetails.textContent =
        "No friends yet. Play a network game, then press ADD FRIEND during the match.";
    } else {
      for (const friend of friends) {
        const row = document.createElement("button");
        row.type = "button";
        row.className = "friend-row" + (friend.id === this.selectedFriendId ? " selected" : "");
        row.dataset.friendId = friend.id;
        const when = formatFriendTime(friend.last_played);
        const mode = friendModeLabel(friend.mode);
        const saved = this.friendAddress(friend) ? "address saved" : "no address";
        row.textContent = `${friend.name}  \u00B7  ${mode}  \u00B7  ${saved}  \u00B7  ${when}`;
        list.appendChild(row);
      }
      const count = friends.length;
      this.el.friendDetails.textContent =
        `${count} ${count === 1 ? "friend" : "friends"}. Select one to challenge.`;
    }

    this.el.friendAddress.disabled = true;
    this.el.friendAddress.value = "";
    this.el.saveAddressBtn.disabled = true;
    this.el.challengeBtn.disabled = true;
    this.el.removeFriendBtn.disabled = true;
    this.refreshFriendsButton();
  },

  friendAddress(friend) {
    const fid = String((friend && friend.id) || "").trim();
    const saved = String((friend && friend.address) || "").trim();
    if (!fid) return saved;
    return friendAddressFor(fid, saved, friend.mode).address;
  },

  selectFriend(friendId) {
    const friend = this.profile.getFriend(friendId);
    if (!friend) return;
    this.selectedFriendId = friendId;
    for (const row of this.el.friendsList.querySelectorAll(".friend-row")) {
      row.classList.toggle("selected", row.dataset.friendId === friendId);
    }

    const name = friend.name || "Friend";
    const mode = friendModeLabel(friend.mode);
    const when = formatFriendTime(friend.last_played);
    const address = this.friendAddress(friend);

    if (isSharingCode(address)) {
      const shown = address.length > 48 ? address.slice(0, 48) + "..." : address;
      this.el.friendDetails.textContent =
        `${name}  \u00B7  ${mode}  \u00B7  last played ${when}\nSaved address: ${shown}`;
      this.el.challengeBtn.disabled = false;
    } else {
      this.el.friendDetails.textContent =
        `${name}  \u00B7  ${mode}  \u00B7  last played ${when}\n` +
        `No saved address. Paste the address ${name} sends you below.`;
      this.el.challengeBtn.disabled = true;
    }
    this.el.friendAddress.disabled = false;
    this.el.friendAddress.value = address;
    this.el.saveAddressBtn.disabled = false;
    this.el.removeFriendBtn.disabled = false;
  },

  saveFriendAddress() {
    if (!this.selectedFriendId) return;
    const friend = this.profile.getFriend(this.selectedFriendId);
    if (!friend) return;

    const resolved = friendAddressFromInput(
      friend.id, this.el.friendAddress.value, friend.mode
    );
    if (!resolved) {
      this.alertDialog("Friend Address",
        "Paste the share address your friend sends you, like NCF#...");
      return;
    }
    if (!this.profile.setFriendAddress(friend.id, resolved.address, resolved.mode)) {
      this.alertDialog("Friend Address", "Could not save the address.");
      return;
    }
    this.refreshFriendsList();
    this.selectFriend(friend.id);
    this.el.friendDetails.textContent =
      `Address saved for ${friend.name}. Press CHALLENGE when ${friend.name} is hosting.`;
  },

  challengeFriend() {
    if (!this.selectedFriendId) return;
    const friend = this.profile.getFriend(this.selectedFriendId);
    if (!friend) return;
    const name = friend.name || "Friend";
    const address = this.friendAddress(friend);
    if (!isSharingCode(address)) {
      this.alertDialog("Challenge",
        `No usable address is saved for ${name}. Paste the address ${name} sends you above.`);
      return;
    }

    if (this.isHost && (this.mode === "LAN" || this.mode === "ONLINE")) {
      this.confirmDialog(
        "Stop Hosting?",
        `Stop hosting and challenge ${name}?\n\nYour current share address will stop working.`
      ).then((accepted) => {
        if (!accepted) return;
        this.closeFriends();
        this.setupLobby();
        this.el.statusText.textContent = `Challenging ${name}...`;
        this.el.joinEntry.value = "";
        this.connectWithAddress(address, name);
      });
      return;
    }

    this.closeFriends();
    this.showScreen("lobby");
    this.el.statusText.textContent = `Challenging ${name}...`;
    this.connectWithAddress(address, name);
  },

  removeSelectedFriend() {
    if (!this.selectedFriendId) return;
    const friend = this.profile.getFriend(this.selectedFriendId);
    if (!friend) return;
    const name = friend.name || "Friend";
    this.confirmDialog("Remove Friend", `Remove ${name} from your friends?`).then((ok) => {
      if (!ok) return;
      this.profile.removeFriend(friend.id);
      this.selectedFriendId = null;
      this.refreshFriendsList();
      this.refreshLastOpponentButton();
    });
  },

  /* ---------------- dialogs ---------------- */

  showDialog(title, text, buttons) {
    const el = this.el;
    return new Promise((resolve) => {
      el.modalTitle.textContent = title;
      el.modalText.textContent = text;
      el.modalButtons.innerHTML = "";

      const finish = (value) => {
        el.modalBackdrop.classList.add("hidden");
        document.removeEventListener("keydown", onKey);
        resolve(value);
      };
      const onKey = (event) => {
        if (event.key === "Escape" || event.key === "Enter") {
          event.preventDefault();
          finish(buttons.length ? buttons[buttons.length - 1].value : true);
        }
      };

      for (const spec of buttons) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn " + (spec.variant || "grey");
        btn.textContent = spec.label;
        btn.addEventListener("click", () => finish(spec.value));
        el.modalButtons.appendChild(btn);
        if (spec.primary) setTimeout(() => btn.focus(), 0);
      }

      document.addEventListener("keydown", onKey);
      el.modalBackdrop.classList.remove("hidden");
      const first = el.modalButtons.querySelector("button");
      if (first) first.focus();
    });
  },

  alertDialog(title, text) {
    return this.showDialog(title, text, [{ label: "OK", value: true, variant: "blue" }]);
  },

  confirmDialog(title, text) {
    return this.showDialog(title, text, [
      { label: "NO", value: false, variant: "grey" },
      { label: "YES", value: true, variant: "blue" },
    ]);
  },
};

document.addEventListener("DOMContentLoaded", () => App.init());
