/* Neon Checkers - network transports.
   Local Wi-Fi: BroadcastChannel discovery and messaging between browser windows.
   Internet: WebRTC data channel. A public WebTorrent tracker relays the WebRTC
   handshake. The room key comes from the host's saved profile id, so a friend's
   address stays the same in every session. No game server is used. */

"use strict";

const NET_BUS_NAME = "neon_checkers_lan_v1";
const TRACKERS = [
  "wss://tracker.openwebtorrent.com",
  "wss://tracker.webtorrent.dev",
];
const ICE_SERVERS = [
  { urls: ["stun:stun.l.google.com:19302", "stun:stun.cloudflare.com:3478"] },
];
const SIGNAL_CONNECT_TIMEOUT = 6000;
const JOIN_TIMEOUT = 45000;
const TRACKER_KEEPALIVE = 15000;

function waitForIce(pc, timeoutMs = 5000) {
  return new Promise((resolve) => {
    if (pc.iceGatheringState === "complete") {
      resolve();
      return;
    }
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      pc.removeEventListener("icegatheringstatechange", onChange);
      resolve();
    };
    const onChange = () => {
      if (pc.iceGatheringState === "complete") finish();
    };
    pc.addEventListener("icegatheringstatechange", onChange);
    setTimeout(finish, timeoutMs);
  });
}

function randomRoomPart(length) {
  const alphabet = "abcdefghijklmnopqrstuvwxyz0123456789";
  const bytes = new Uint8Array(length);
  crypto.getRandomValues(bytes);
  let out = "";
  for (const b of bytes) out += alphabet[b % alphabet.length];
  return out;
}

function roomInfoHash(hostId) {
  const hex = String(hostId || "").toLowerCase().replace(/[^0-9a-f]/g, "");
  if (hex.length < 8) return "";
  return ("nc" + hex.slice(0, 18)).padEnd(20, "0");
}

/* ---------- transport over BroadcastChannel (same browser / same machine) ---------- */

class BusTransport {
  constructor(bus, selfId) {
    this.bus = bus;
    this.selfId = selfId;
    this.peerId = null;
    this.closed = false;
    this.onOpen = null;
    this.onMessage = null;
    this.onClose = null;
    this._handler = (event) => this._handle(event.data);
    bus.addEventListener("message", this._handler);
  }

  _handle(data) {
    if (this.closed || !data || data.ch !== "neon") return;
    if (data.to !== this.selfId) return;

    if (data.kind === "bye") {
      if (!this.peerId || data.from === this.peerId) this._closed();
      return;
    }
    if (data.kind !== "msg") return;

    if (!this.peerId) {
      this.peerId = data.from;
      if (this.onOpen) this.onOpen(data.payload);
      return;
    }
    if (data.from !== this.peerId) return;
    if (this.onMessage) this.onMessage(data.payload);
  }

  send(payload) {
    if (this.closed || !this.peerId) return;
    try {
      this.bus.postMessage({
        ch: "neon",
        kind: "msg",
        to: this.peerId,
        from: this.selfId,
        payload,
      });
    } catch (err) {
      /* ignore */
    }
  }

  _closed() {
    if (this.closed) return;
    this.closed = true;
    this.bus.removeEventListener("message", this._handler);
    if (this.onClose) this.onClose();
  }

  close() {
    if (this.closed) return;
    if (this.peerId) {
      try {
        this.bus.postMessage({
          ch: "neon", kind: "bye", to: this.peerId, from: this.selfId,
        });
      } catch (err) {
        /* ignore */
      }
    }
    this.closed = true;
    this.bus.removeEventListener("message", this._handler);
  }
}

/* ---------- transport over a WebRTC data channel ---------- */

class RtcTransport {
  constructor(pc) {
    this.pc = pc;
    this.dc = null;
    this.closedFlag = false;
    this.onOpen = null;
    this.onMessage = null;
    this.onClose = null;
    pc.addEventListener("connectionstatechange", () => {
      if (pc.connectionState === "failed" || pc.connectionState === "closed") {
        this._closed();
      }
    });
  }

  attach(dc) {
    this.dc = dc;
    dc.addEventListener("open", () => {
      if (this.onOpen) this.onOpen();
    });
    dc.addEventListener("message", (event) => {
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch (err) {
        return;
      }
      if (this.onMessage) this.onMessage(msg);
    });
    dc.addEventListener("close", () => this._closed());
    if (dc.readyState === "open" && this.onOpen) this.onOpen();
  }

  send(payload) {
    if (this.dc && this.dc.readyState === "open") {
      try {
        this.dc.send(JSON.stringify(payload));
      } catch (err) {
        /* ignore */
      }
    }
  }

  _closed() {
    if (this.closedFlag) return;
    this.closedFlag = true;
    try { this.pc.close(); } catch (err) { /* ignore */ }
    if (this.onClose) this.onClose();
  }

  close() {
    if (this.closedFlag) return;
    this.closedFlag = true;
    try { if (this.dc) this.dc.close(); } catch (err) { /* ignore */ }
    try { this.pc.close(); } catch (err) { /* ignore */ }
  }
}

/* ---------- public network helper ---------- */

const Net = {
  bus: null,
  transport: null,
  beaconTimer: null,
  discoveryTimer: null,
  hostsMap: new Map(),
  discoveryCallback: null,
  _discoveryListener: null,

  signalSocket: null,
  roomState: null,
  pendingPc: null,
  keepAliveTimer: null,
  joinTimer: null,
  reconnectTimer: null,

  busAvailable() {
    return typeof BroadcastChannel !== "undefined";
  },

  getBus() {
    if (this.bus) return this.bus;
    if (!this.busAvailable()) return null;
    try {
      this.bus = new BroadcastChannel(NET_BUS_NAME);
    } catch (err) {
      return null;
    }
    return this.bus;
  },

  startDiscovery(callback) {
    const bus = this.getBus();
    if (!bus) return false;
    this.discoveryCallback = callback;

    if (!this._discoveryListener) {
      this._discoveryListener = (event) => {
        const data = event.data;
        if (!data || data.ch !== "neon" || data.kind !== "beacon") return;
        if (!data.hostId) return;
        this.hostsMap.set(data.hostId, {
          id: data.hostId,
          name: data.host || "Player",
          address: LAN_PREFIX + data.hostId,
          ts: Date.now(),
        });
        if (this.discoveryCallback) this.discoveryCallback();
      };
      bus.addEventListener("message", this._discoveryListener);
    }

    if (!this.discoveryTimer) {
      this.discoveryTimer = setInterval(() => {
        const now = Date.now();
        let changed = false;
        for (const [id, host] of this.hostsMap) {
          if (now - host.ts > 4500) {
            this.hostsMap.delete(id);
            changed = true;
          }
        }
        if (changed && this.discoveryCallback) this.discoveryCallback();
      }, 2000);
    }
    return true;
  },

  stopDiscovery() {
    const bus = this.getBus();
    if (bus && this._discoveryListener) {
      bus.removeEventListener("message", this._discoveryListener);
    }
    this._discoveryListener = null;
    if (this.discoveryTimer) {
      clearInterval(this.discoveryTimer);
      this.discoveryTimer = null;
    }
    this.hostsMap.clear();
  },

  hosts() {
    return [...this.hostsMap.values()];
  },

  startBeacon(hostId, name) {
    this.stopBeacon();
    const bus = this.getBus();
    if (!bus) return;
    const send = () => {
      try {
        bus.postMessage({
          ch: "neon",
          kind: "beacon",
          game: "NEON_CHECKERS_HOST",
          hostId,
          host: name,
        });
      } catch (err) {
        /* ignore */
      }
    };
    send();
    this.beaconTimer = setInterval(send, 1500);
  },

  stopBeacon() {
    if (this.beaconTimer) {
      clearInterval(this.beaconTimer);
      this.beaconTimer = null;
    }
  },

  hostLan(profile, handlers) {
    const bus = this.getBus();
    if (!bus) {
      throw new Error("Local play needs the page opened from a local web address (http://localhost).");
    }
    this.close();
    const hostId = stableLanId(profile.id);
    const transport = new BusTransport(bus, hostId);
    transport.onOpen = (payload) => { if (handlers.onOpen) handlers.onOpen(payload); };
    transport.onMessage = (msg) => { if (handlers.onMessage) handlers.onMessage(msg); };
    transport.onClose = () => { if (handlers.onClose) handlers.onClose(); };
    this.transport = transport;
    this.startBeacon(hostId, profile.name);
    return { hostId, address: stableLanAddress(profile.id) };
  },

  joinLan(hostId, profile, handlers) {
    const bus = this.getBus();
    if (!bus) {
      throw new Error("Local play needs the page opened from a local web address (http://localhost).");
    }
    this.close();
    const selfId = stableLanId(profile.id);
    const transport = new BusTransport(bus, selfId);
    transport.peerId = hostId;
    transport.onMessage = (msg) => { if (handlers.onMessage) handlers.onMessage(msg); };
    transport.onClose = () => { if (handlers.onClose) handlers.onClose(); };
    transport.onOpen = () => { if (handlers.onOpen) handlers.onOpen(); };
    this.transport = transport;
    transport.send({
      type: "HELLO",
      profile: profile.networkInfo(),
    });
    return true;
  },

  /* ---------- internet play ---------- */

  hostRoom(hostId, handlers) {
    if (typeof RTCPeerConnection === "undefined") {
      throw new Error("This browser does not support direct internet play.");
    }
    const infoHash = roomInfoHash(hostId);
    if (!infoHash) throw new Error("Your profile has no usable id.");
    this.close();
    this.roomState = {
      role: "host",
      hostId: String(hostId),
      infoHash,
      peerId: randomRoomPart(20),
      handlers: handlers || {},
      connected: false,
      accepting: false,
      acceptTimer: null,
    };
    this._connectSignal(true);
    return { address: stableAddressFor(hostId), infoHash };
  },

  async joinRoom(hostId, handlers) {
    if (typeof RTCPeerConnection === "undefined") {
      throw new Error("This browser does not support direct internet play.");
    }
    const infoHash = roomInfoHash(hostId);
    if (!infoHash) throw new Error("That share address is not valid.");
    this.close();

    const pc = new RTCPeerConnection({ iceServers: ICE_SERVERS });
    const transport = new RtcTransport(pc);
    transport.attach(pc.createDataChannel("game", { ordered: true }));
    transport.onOpen = () => this._transportOpened();
    transport.onMessage = (msg) => this._roomMessage(msg);
    transport.onClose = () => this._transportClosed();
    this.transport = transport;

    this.roomState = {
      role: "guest",
      hostId: String(hostId),
      infoHash,
      peerId: randomRoomPart(20),
      handlers: handlers || {},
      connected: false,
      offerId: randomRoomPart(20),
      offerSdp: "",
      offeredOnce: false,
      answered: false,
      acceptTimer: null,
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    await waitForIce(pc);
    if (!this.roomState || this.roomState.role !== "guest") {
      try { pc.close(); } catch (err) { /* ignore */ }
      return { address: stableAddressFor(hostId) };
    }
    this.roomState.offerSdp = pc.localDescription.sdp;
    this._connectSignal(true);

    this.joinTimer = setTimeout(() => this._joinTimedOut(), JOIN_TIMEOUT);
    return { address: stableAddressFor(hostId) };
  },

  send(payload) {
    if (this.transport) this.transport.send(payload);
  },

  close() {
    const room = this.roomState;
    if (this.signalSocket) {
      try {
        if (this.signalSocket.readyState === WebSocket.OPEN && room) {
          this.signalSocket.send(JSON.stringify({
            action: "announce",
            info_hash: room.infoHash,
            peer_id: room.peerId,
            event: "stopped",
          }));
        }
      } catch (err) {
        /* ignore */
      }
      try { this.signalSocket.close(); } catch (err) { /* ignore */ }
    }
    this.signalSocket = null;
    this.roomState = null;

    if (this.transport) {
      try { this.transport.close(); } catch (err) { /* ignore */ }
    }
    this.transport = null;

    if (this.pendingPc) {
      try { this.pendingPc.close(); } catch (err) { /* ignore */ }
    }
    this.pendingPc = null;

    if (this.keepAliveTimer) clearInterval(this.keepAliveTimer);
    if (this.joinTimer) clearTimeout(this.joinTimer);
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    if (room && room.acceptTimer) clearTimeout(room.acceptTimer);
    this.keepAliveTimer = null;
    this.joinTimer = null;
    this.reconnectTimer = null;
    this.stopBeacon();
  },

  _connectSignal(withOffer) {
    if (!this.roomState) return;
    this._attemptTracker(0, withOffer);
  },

  _attemptTracker(index, withOffer) {
    const room = this.roomState;
    if (!room) return;
    if (index >= TRACKERS.length) {
      this._signalUnavailable();
      return;
    }

    let socket;
    try {
      socket = new WebSocket(TRACKERS[index]);
    } catch (err) {
      this._attemptTracker(index + 1, withOffer);
      return;
    }
    this.signalSocket = socket;

    let settled = false;
    const timer = setTimeout(() => fail(), SIGNAL_CONNECT_TIMEOUT);

    const fail = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (this.signalSocket === socket) this.signalSocket = null;
      try { socket.close(); } catch (err) { /* ignore */ }
      if (this.roomState === room) this._attemptTracker(index + 1, withOffer);
    };

    socket.onerror = () => fail();
    socket.onopen = () => {
      if (settled) {
        try { socket.close(); } catch (err) { /* ignore */ }
        return;
      }
      settled = true;
      clearTimeout(timer);
      if (this.roomState !== room) {
        try { socket.close(); } catch (err) { /* ignore */ }
        return;
      }
      this._trackerReady(withOffer);
    };
    socket.onmessage = (event) => this._onSignal(event.data);
    socket.onclose = () => {
      if (!settled) {
        fail();
        return;
      }
      if (this.signalSocket !== socket) return;
      if (this.roomState === room && !room.connected) this._scheduleReconnect();
    };
  },

  _trackerReady(withOffer) {
    const room = this.roomState;
    if (!room) return;
    if (withOffer && room.role === "guest") {
      this._sendOffer();
    } else {
      this._announce({}, true);
    }
    this._startKeepAlive();
    if (room.handlers.onReady) room.handlers.onReady();
  },

  _startKeepAlive() {
    if (this.keepAliveTimer) clearInterval(this.keepAliveTimer);
    this.keepAliveTimer = setInterval(() => {
      const room = this.roomState;
      if (!room) return;
      if (room.role === "guest" && !room.connected && !room.answered) {
        this._sendOffer();
      } else {
        this._announce({});
      }
    }, TRACKER_KEEPALIVE);
  },

  _announce(extra, withStart = false) {
    const room = this.roomState;
    const socket = this.signalSocket;
    if (!room || !socket || socket.readyState !== WebSocket.OPEN) return;
    const payload = {
      action: "announce",
      info_hash: room.infoHash,
      peer_id: room.peerId,
      uploaded: 0,
      downloaded: 0,
      left: 0,
      numwant: 5,
    };
    if (withStart) payload.event = "started";
    Object.assign(payload, extra);
    try {
      socket.send(JSON.stringify(payload));
    } catch (err) {
      /* ignore */
    }
  },

  _sendOffer() {
    const room = this.roomState;
    if (!room || room.role !== "guest" || !room.offerSdp) return;
    if (room.connected || room.answered) return;
    this._announce({
      offers: [{
        offer: { type: "offer", sdp: room.offerSdp },
        offer_id: room.offerId,
      }],
    }, !room.offeredOnce);
    room.offeredOnce = true;
  },

  _onSignal(raw) {
    let msg;
    try {
      msg = JSON.parse(raw);
    } catch (err) {
      return;
    }
    if (!msg || msg.action !== "announce") return;
    const room = this.roomState;
    if (!room) return;

    if (msg.offer && msg.offer.sdp) {
      if (room.role === "host") this._acceptOffer(msg);
      return;
    }
    if (msg.answer && msg.answer.sdp) {
      if (room.role !== "guest") return;
      if (room.offerId && msg.offer_id && msg.offer_id !== room.offerId) return;
      this._applyAnswer(msg.answer);
    }
  },

  async _acceptOffer(msg) {
    const room = this.roomState;
    if (!room || room.role !== "host" || room.connected || room.accepting) return;
    room.accepting = true;

    const pc = new RTCPeerConnection({ iceServers: ICE_SERVERS });
    this.pendingPc = pc;
    const transport = new RtcTransport(pc);
    transport.onOpen = () => {
      if (this.roomState !== room) return;
      if (this.transport && this.transport !== transport) {
        try { this.transport.close(); } catch (err) { /* ignore */ }
      }
      this.transport = transport;
      this._transportOpened();
    };
    transport.onMessage = (message) => this._roomMessage(message);
    transport.onClose = () => this._transportClosed();
    pc.ondatachannel = (event) => transport.attach(event.channel);

    try {
      await pc.setRemoteDescription(msg.offer);
      const answer = await pc.createAnswer();
      await pc.setLocalDescription(answer);
      await waitForIce(pc);
      if (this.roomState !== room) {
        try { pc.close(); } catch (err) { /* ignore */ }
        return;
      }
      if (!this._sendAnswer(msg.peer_id, msg.offer_id, pc.localDescription.sdp)) {
        room.accepting = false;
        this.pendingPc = null;
        try { pc.close(); } catch (closeErr) { /* ignore */ }
        return;
      }
      if (room.acceptTimer) clearTimeout(room.acceptTimer);
      room.acceptTimer = setTimeout(() => {
        if (this.roomState !== room || room.connected) return;
        room.accepting = false;
        if (this.pendingPc === pc) this.pendingPc = null;
        try { pc.close(); } catch (closeErr) { /* ignore */ }
      }, 8000);
    } catch (err) {
      room.accepting = false;
      try { pc.close(); } catch (closeErr) { /* ignore */ }
    }
  },

  _sendAnswer(peerId, offerId, sdp) {
    const room = this.roomState;
    const socket = this.signalSocket;
    if (!room || !socket || socket.readyState !== WebSocket.OPEN) return false;
    try {
      socket.send(JSON.stringify({
        action: "announce",
        info_hash: room.infoHash,
        peer_id: room.peerId,
        to_peer_id: peerId,
        offer_id: offerId,
        answer: { type: "answer", sdp },
      }));
      return true;
    } catch (err) {
      return false;
    }
  },

  _applyAnswer(answer) {
    const room = this.roomState;
    if (!room || room.role !== "guest" || room.answered) return;
    const transport = this.transport;
    if (!transport || !transport.pc) return;
    room.answered = true;
    transport.pc.setRemoteDescription(answer).catch(() => {
      room.answered = false;
    });
  },

  _transportOpened() {
    const room = this.roomState;
    if (!room) return;
    room.connected = true;
    room.accepting = false;
    this.pendingPc = null;
    if (room.acceptTimer) {
      clearTimeout(room.acceptTimer);
      room.acceptTimer = null;
    }
    if (this.joinTimer) {
      clearTimeout(this.joinTimer);
      this.joinTimer = null;
    }
    if (room.handlers.onOpen) room.handlers.onOpen();
  },

  _roomMessage(msg) {
    const room = this.roomState;
    if (!room) return;
    if (room.handlers.onMessage) room.handlers.onMessage(msg);
  },

  _transportClosed() {
    const room = this.roomState;
    if (!room) return;
    const handlers = room.handlers;
    this.close();
    if (handlers.onClose) handlers.onClose();
  },

  _joinTimedOut() {
    this.joinTimer = null;
    const room = this.roomState;
    if (!room || room.connected || room.role !== "guest") return;
    const handlers = room.handlers;
    this.close();
    if (handlers.onTimeout) handlers.onTimeout();
  },

  _signalUnavailable() {
    const room = this.roomState;
    if (!room) return;
    const handlers = room.handlers;
    this.close();
    if (handlers.onUnavailable) handlers.onUnavailable();
  },

  _scheduleReconnect() {
    if (this.reconnectTimer) return;
    const room = this.roomState;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (this.roomState === room && !room.connected) {
        this._connectSignal(room.role === "guest");
      }
    }, 3000);
  },
};
