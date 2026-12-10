import tkinter as tk
from tkinter import messagebox
import socket
import threading
import json
import hashlib
import random
import time
import copy
import sys
import os
import uuid
import ipaddress
import re
import struct
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
import traceback
from urllib.parse import urljoin
from xml.sax.saxutils import escape as xml_escape

try:
    import winsound
    HAS_WINSOUND = True
except ImportError:
    HAS_WINSOUND = False

TCP_PORT = 5555
UDP_DISCOVERY_PORT = 5556
BOARD_SIZE = 8
TILE_SIZE = 72
JOIN_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
JOIN_CODE_LENGTH = 6
HOST_HELLO_TIMEOUT = 8.0


def resource_path(relative_path):
    """Get absolute path to resource, works for dev and for PyInstaller --onefile."""
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


PROFILE_SCHEMA = 1
PROFILE_DIR = os.path.join(os.path.expanduser("~"), ".neon_checkers")
PROFILE_PATH = os.path.join(PROFILE_DIR, "profile.json")


class PlayerProfile:
    """Local player identity and stats, saved between sessions.

    The file stays on this computer. network_info() is the small payload that a
    future game server can use for login, so the stable id does not change.
    """

    STAT_KEYS = ("games", "wins", "losses")
    FRIEND_MODES = ("LAN", "ONLINE")

    def __init__(self, path=PROFILE_PATH):
        self.path = path
        self.schema = PROFILE_SCHEMA
        self.id = uuid.uuid4().hex
        self.name = self.sanitize_name(socket.gethostname()) or "Player"
        self.created = int(time.time())
        self.stats = {key: 0 for key in self.STAT_KEYS}
        self.friend_code = self.stable_friend_code(self.id)
        self.friends = []
        loaded = self.load()
        if loaded or not os.path.exists(self.path):
            self.save()

    @staticmethod
    def sanitize_name(name):
        if not isinstance(name, str):
            return ""
        clean = "".join(ch for ch in name if ch.isprintable()).strip()
        return clean[:20]

    @staticmethod
    def stable_friend_code(seed):
        """Build a code from the stable profile id.

        The code does not change when the profile file cannot be written, so a
        saved friend address keeps working after a restart.
        """
        digest = hashlib.sha256(str(seed).encode("utf-8")).digest()
        return "".join(
            JOIN_CODE_ALPHABET[byte % len(JOIN_CODE_ALPHABET)]
            for byte in digest[:JOIN_CODE_LENGTH]
        )

    def ensure_friend_code(self):
        """Keep the share code stable and save it when possible."""
        code = str(self.friend_code or "").strip().upper()
        if len(code) != JOIN_CODE_LENGTH or any(
            ch not in JOIN_CODE_ALPHABET for ch in code
        ):
            code = self.stable_friend_code(self.id)
        self.friend_code = code
        return self.save()

    @staticmethod
    def normalize_friend(entry):
        if not isinstance(entry, dict):
            return None
        fid = str(entry.get("id") or "").strip()[:64]
        name = PlayerProfile.sanitize_name(entry.get("name"))
        if not fid or not name:
            return None
        address = str(entry.get("address") or "").strip()[:100]
        mode = str(entry.get("mode") or "").strip().upper()
        if mode not in PlayerProfile.FRIEND_MODES:
            mode = ""
        try:
            last_played = max(0, int(entry.get("last_played", 0)))
        except (TypeError, ValueError):
            last_played = 0
        return {
            "id": fid,
            "name": name,
            "address": address,
            "mode": mode,
            "last_played": last_played,
        }

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        self.id = str(data.get("id") or self.id)
        self.name = self.sanitize_name(data.get("name")) or self.name
        try:
            self.created = int(data.get("created", self.created))
        except (TypeError, ValueError):
            pass
        stats = data.get("stats")
        if isinstance(stats, dict):
            for key in self.STAT_KEYS:
                try:
                    self.stats[key] = max(0, int(stats.get(key, 0)))
                except (TypeError, ValueError):
                    self.stats[key] = 0
        code = str(data.get("friend_code") or "").strip().upper()
        if len(code) == JOIN_CODE_LENGTH and all(ch in JOIN_CODE_ALPHABET for ch in code):
            self.friend_code = code
        else:
            self.friend_code = self.stable_friend_code(self.id)
        friends = {}
        raw_friends = data.get("friends")
        if isinstance(raw_friends, list):
            for entry in raw_friends:
                friend = self.normalize_friend(entry)
                if friend:
                    friends[friend["id"]] = friend
        self.friends = list(friends.values())
        return True

    def save(self):
        payload = {
            "schema": self.schema,
            "id": self.id,
            "name": self.name,
            "created": self.created,
            "stats": dict(self.stats),
            "friend_code": self.friend_code,
            "friends": [dict(friend) for friend in self.friends],
        }
        tmp_path = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
            os.replace(tmp_path, self.path)
            return True
        except OSError:
            return False

    def get_friend(self, fid):
        fid = str(fid or "").strip()
        if not fid:
            return None
        for friend in self.friends:
            if friend.get("id") == fid:
                return friend
        return None

    def is_friend(self, fid):
        return self.get_friend(fid) is not None

    def add_friend(self, fid, name, address="", mode=""):
        fid = str(fid or "").strip()[:64]
        name = self.sanitize_name(name)
        if not fid or not name:
            return False
        friend = self.get_friend(fid)
        if friend is None:
            friend = {
                "id": fid,
                "name": name,
                "address": "",
                "mode": "",
                "last_played": 0,
            }
            self.friends.append(friend)
        friend["name"] = name
        address = str(address or "").strip()[:100]
        if address:
            friend["address"] = address
        mode = str(mode or "").strip().upper()
        if mode in self.FRIEND_MODES:
            friend["mode"] = mode
        friend["last_played"] = int(time.time())
        return self.save()

    def touch_friend(self, fid, name, address=None, mode=None):
        friend = self.get_friend(fid)
        if friend is None:
            return False
        name = self.sanitize_name(name)
        if name:
            friend["name"] = name
        if address:
            friend["address"] = str(address).strip()[:100]
        mode = str(mode or "").strip().upper()
        if mode in self.FRIEND_MODES:
            friend["mode"] = mode
        friend["last_played"] = int(time.time())
        return self.save()

    def set_friend_address(self, fid, address, mode=""):
        friend = self.get_friend(fid)
        if friend is None:
            return False
        friend["address"] = str(address or "").strip()[:100]
        mode = str(mode or "").strip().upper()
        if mode in self.FRIEND_MODES:
            friend["mode"] = mode
        return self.save()

    def remove_friend(self, fid):
        fid = str(fid or "").strip()
        before = len(self.friends)
        self.friends = [friend for friend in self.friends if friend.get("id") != fid]
        if len(self.friends) == before:
            return False
        self.save()
        return True

    def record_result(self, outcome):
        if outcome not in ("win", "loss"):
            return
        self.stats["games"] += 1
        self.stats["wins" if outcome == "win" else "losses"] += 1
        self.save()

    @property
    def win_rate(self):
        if not self.stats["games"]:
            return 0.0
        return 100.0 * self.stats["wins"] / self.stats["games"]

    def network_info(self):
        return {
            "id": self.id,
            "name": self.name,
            "schema": self.schema,
            "friend_code": self.friend_code,
        }


POWERUPS = {
    "BOOST": {"symbol": "⚡", "color": "#facc15", "desc": "Boost: Grants an extra turn immediately."},
    "SHIELD": {"symbol": "🛡️", "color": "#38bdf8", "desc": "Shield: Blocks the next capture attempt."},
    "PORTAL": {"symbol": "🌀", "color": "#e879f9", "desc": "Portal: Teleports piece to a random open tile."},
    "BOMB": {"symbol": "💥", "color": "#fb923c", "desc": "Bomb: Destroys adjacent enemy pieces on impact."}
}

DIFFICULTY_CONFIG = {
    "Easy": {"depth": 1, "randomness": 0.65, "color": "#4ade80"},
    "Medium": {"depth": 2, "randomness": 0.20, "color": "#38bdf8"},
    "Hard": {"depth": 3, "randomness": 0.05, "color": "#facc15"},
    "Insane": {"depth": 5, "randomness": 0.0, "color": "#f43f5e"}
}


class SoundFX:
    def __init__(self):
        self.muted = False

    def play(self, effect):
        if self.muted:
            return
        threading.Thread(target=self._play_worker, args=(effect,), daemon=True).start()

    def _tone(self, freq, dur_ms):
        if HAS_WINSOUND:
            try:
                winsound.Beep(int(freq), int(dur_ms))
            except Exception:
                pass
        else:
            try:
                sys.stdout.write("\a")
                sys.stdout.flush()
            except Exception:
                pass

    def _play_worker(self, effect):
        if effect == "move":
            self._tone(440, 45)
        elif effect == "select":
            self._tone(580, 30)
        elif effect == "capture":
            self._tone(320, 55)
            self._tone(210, 75)
        elif effect == "shield_block":
            self._tone(660, 50)
            self._tone(880, 70)
        elif effect == "king":
            self._tone(523, 60)
            self._tone(659, 60)
            self._tone(784, 110)
        elif effect == "powerup":
            self._tone(600, 45)
            self._tone(800, 45)
            self._tone(1050, 80)
        elif effect == "bomb":
            self._tone(180, 80)
            self._tone(120, 120)
        elif effect == "chat":
            self._tone(920, 40)
        elif effect == "win":
            for f in (523, 659, 784, 1046):
                self._tone(f, 80)
        elif effect == "lose":
            for f in (440, 392, 349, 293):
                self._tone(f, 95)


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def format_host_port(host, port):
    host = str(host).strip()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{int(port)}"


def split_host_port(text, default_port=TCP_PORT):
    """Turn 'host', 'host:port', or '[ipv6]:port' into (host, port)."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        ipaddress.ip_address(text)
        return text, default_port
    except ValueError:
        pass
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            return None
        host = text[1:end]
        rest = text[end + 1:]
        if not rest:
            return host, default_port
        if not rest.startswith(":"):
            return None
        port_text = rest[1:]
    elif text.count(":") == 1:
        host, port_text = text.rsplit(":", 1)
    else:
        return None
    if not host or not port_text.isdigit():
        return None
    port = int(port_text)
    if not 1 <= port <= 65535:
        return None
    return host, port


def split_share_target(text):
    """Split 'address#code' into (host, port, code or None)."""
    text = (text or "").strip()
    code = None
    if "#" in text:
        text, code_text = text.rsplit("#", 1)
        code_text = code_text.strip().upper()
        if code_text:
            code = code_text[:32]
    parsed = split_host_port(text)
    if not parsed:
        return None
    return parsed[0], parsed[1], code


def online_challenge_allowed(
    host_code, client_code, target_id, host_id, client_id, known_guest
):
    """Accept a saved friend even when the host share code changed."""
    if client_code and host_code and client_code == host_code:
        return True
    if target_id and host_id and target_id == host_id:
        return True
    if client_id and known_guest:
        return True
    return False


def is_local_address(host):
    try:
        address = ipaddress.ip_address(str(host).strip())
    except ValueError:
        name = str(host).strip().lower()
        return name == "localhost" or name.endswith(".local")
    return address.is_private or address.is_loopback or address.is_link_local


def is_global_ipv4(ip):
    try:
        return ipaddress.IPv4Address(str(ip).strip()).is_global
    except ValueError:
        return False


def get_global_ipv6():
    """Return this computer's public IPv6 address, if it has one."""
    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        try:
            sock.connect(("2001:4860:4860::8888", 80))
            ip = sock.getsockname()[0].split("%")[0]
            if ipaddress.IPv6Address(ip).is_global:
                return ip
        finally:
            sock.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET6):
            ip = info[4][0].split("%")[0]
            try:
                if ipaddress.IPv6Address(ip).is_global:
                    return ip
            except ValueError:
                continue
    except Exception:
        pass
    return None


STUN_SERVERS = (("stun.l.google.com", 19302), ("stun.cloudflare.com", 3478))
UPNP_IGD_ST = "urn:schemas-upnp-org:device:InternetGatewayDevice:1"


def parse_stun_response(data, transaction_id):
    if len(data) < 20:
        return None
    if struct.unpack("!H", data[0:2])[0] != 0x0101:
        return None
    if data[4:8] != b"\x21\x12\xa4\x42" or data[8:20] != transaction_id:
        return None
    length = struct.unpack("!H", data[2:4])[0]
    offset = 20
    end = min(20 + length, len(data))
    while offset + 4 <= end:
        attr_type, attr_len = struct.unpack("!HH", data[offset:offset + 4])
        value = data[offset + 4:offset + 4 + attr_len]
        if attr_type == 0x0020 and len(value) >= 8 and value[1] == 0x01:
            port = struct.unpack("!H", value[2:4])[0] ^ 0x2112
            if not port:
                return None
            raw_ip = bytes(a ^ b for a, b in zip(value[4:8], b"\x21\x12\xa4\x42"))
            return socket.inet_ntoa(raw_ip)
        if attr_type == 0x0001 and len(value) >= 8 and value[1] == 0x01:
            return socket.inet_ntoa(value[4:8])
        offset += 4 + ((attr_len + 3) // 4) * 4
    return None


def stun_public_ip():
    """Ask a public STUN server for this computer's outer IP address."""
    for host, port in STUN_SERVERS:
        transaction_id = os.urandom(12)
        request = struct.pack("!HHI", 0x0001, 0, 0x2112A442) + transaction_id
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(1.5)
            sock.sendto(request, (host, port))
            data, _ = sock.recvfrom(2048)
        except Exception:
            sock.close()
            continue
        sock.close()
        ip = parse_stun_response(data, transaction_id)
        if ip:
            return ip
    return None


def _local_name(tag):
    return tag.rsplit("}", 1)[-1]


def _child_text(element, name):
    for child in element:
        if _local_name(child.tag) == name:
            return (child.text or "").strip()
    return ""


def upnp_discover(timeout=1.8):
    request = (
        "M-SEARCH * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 1\r\n"
        f"ST: {UPNP_IGD_ST}\r\n"
        "\r\n"
    )
    locations = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(0.6)
        sock.sendto(request.encode("utf-8"), ("239.255.255.250", 1900))
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, _ = sock.recvfrom(2048)
            except socket.timeout:
                continue
            text = data.decode("utf-8", "ignore")
            for line in text.splitlines():
                if line.lower().startswith("location:"):
                    location = line.split(":", 1)[1].strip()
                    if location and location not in locations:
                        locations.append(location)
                    break
    except Exception:
        pass
    finally:
        sock.close()
    return locations[:3]


def upnp_find_control(location):
    with urllib.request.urlopen(location, timeout=2.5) as response:
        root = ET.fromstring(response.read(200000))
    base = _child_text(root, "URLBase") or location
    for element in root.iter():
        if _local_name(element.tag) != "service":
            continue
        service_type = _child_text(element, "serviceType")
        if "WANIPConnection" not in service_type and "WANPPPConnection" not in service_type:
            continue
        control_url = _child_text(element, "controlURL")
        if control_url:
            return urljoin(base, control_url), service_type
    return None


def upnp_soap(control_url, service_type, action, args):
    body = "".join(
        f"<{name}>{xml_escape(str(value))}</{name}>" for name, value in args.items()
    )
    envelope = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        f'<s:Body><u:{action} xmlns:u="{service_type}">{body}</u:{action}></s:Body>'
        "</s:Envelope>"
    )
    request = urllib.request.Request(
        control_url,
        data=envelope.encode("utf-8"),
        headers={
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPAction": f'"{service_type}#{action}"',
        },
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        return response.read(200000).decode("utf-8", "ignore")


def upnp_open_port(port):
    local_ip = get_local_ip()
    if not local_ip or local_ip.startswith("127."):
        return None
    for location in upnp_discover():
        try:
            target = upnp_find_control(location)
        except Exception:
            continue
        if not target:
            continue
        control_url, service_type = target
        try:
            upnp_soap(control_url, service_type, "AddPortMapping", {
                "NewRemoteHost": "",
                "NewExternalPort": port,
                "NewProtocol": "TCP",
                "NewInternalPort": port,
                "NewInternalClient": local_ip,
                "NewEnabled": "1",
                "NewPortMappingDescription": "Neon Checkers",
                "NewLeaseDuration": "3600",
            })
        except Exception:
            continue
        external_ip = ""
        try:
            xml = upnp_soap(control_url, service_type, "GetExternalIPAddress", {})
            for element in ET.fromstring(xml).iter():
                if _local_name(element.tag) == "NewExternalIPAddress":
                    external_ip = (element.text or "").strip()
                    break
        except Exception:
            pass
        return {
            "kind": "upnp",
            "control_url": control_url,
            "service_type": service_type,
            "port": port,
            "internal_port": port,
            "ip": external_ip,
        }
    return None


def upnp_close_port(mapping):
    try:
        upnp_soap(
            mapping["control_url"], mapping["service_type"], "DeletePortMapping", {
                "NewRemoteHost": "",
                "NewExternalPort": mapping["port"],
                "NewProtocol": "TCP",
            }
        )
    except Exception:
        pass


def default_gateway_candidates():
    candidates = []
    commands = [["ipconfig"]] if os.name == "nt" else [["ip", "route"], ["netstat", "-rn"]]
    for command in commands:
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8",
                errors="ignore", timeout=3,
                **(({"creationflags": 0x08000000} if os.name == "nt" else {}))
            )
        except Exception:
            continue
        for line in result.stdout.splitlines():
            lower = line.lower()
            if ("gateway" not in lower and not lower.startswith("default")
                    and "网关" not in line and "ゲートウェイ" not in line):
                continue
            match = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", line)
            if match:
                candidates.append(match.group(1))
    local_ip = get_local_ip()
    if local_ip.count(".") == 3 and not local_ip.startswith("127."):
        candidates.append(local_ip.rsplit(".", 1)[0] + ".1")
    unique = []
    for ip in candidates:
        if ip not in unique:
            unique.append(ip)
    return unique[:4]


def _natpmp_exchange(gateway, payload, timeout=0.8):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout)
        sock.sendto(payload, (gateway, 5351))
        data, _ = sock.recvfrom(64)
        return data
    finally:
        sock.close()


def natpmp_open_port(port):
    for gateway in default_gateway_candidates()[:2]:
        external_ip = ""
        try:
            data = _natpmp_exchange(gateway, b"\x00\x00")
            if len(data) >= 12 and data[1] == 128 and struct.unpack("!H", data[2:4])[0] == 0:
                external_ip = socket.inet_ntoa(data[8:12])
        except Exception:
            continue
        try:
            request = struct.pack("!BBHHHI", 0, 2, 0, port, port, 3600)
            data = _natpmp_exchange(gateway, request)
            if len(data) < 16 or data[1] != 130:
                continue
            if struct.unpack("!H", data[2:4])[0] != 0:
                continue
            external_port = struct.unpack("!H", data[10:12])[0]
            if not external_port:
                continue
        except Exception:
            continue
        return {
            "kind": "natpmp",
            "gateway": gateway,
            "port": external_port,
            "internal_port": port,
            "ip": external_ip,
        }
    return None


def natpmp_close_port(mapping):
    try:
        request = struct.pack(
            "!BBHHHI", 0, 130, 0,
            mapping.get("internal_port", TCP_PORT), mapping.get("port", TCP_PORT), 0
        )
        _natpmp_exchange(mapping["gateway"], request)
    except Exception:
        pass


def open_internet_port(port):
    """Try to open one TCP port on the router. Runs only on this computer."""
    mapping = upnp_open_port(port)
    if mapping:
        return mapping
    return natpmp_open_port(port)


def close_internet_port(mapping):
    if not mapping:
        return
    if mapping.get("kind") == "upnp":
        upnp_close_port(mapping)
    elif mapping.get("kind") == "natpmp":
        natpmp_close_port(mapping)


class ModernCheckersLAN:
    def __init__(self, root):
        self.root = root
        self.root.title("Neon Checkers // Single Player, LAN & Internet")
        self.root.configure(bg="#0f172a")
        self.root.resizable(False, False)

        # Apply custom window & taskbar icon if present
        try:
            ico_path = resource_path("neon_checkers_icon.ico")
            if os.path.exists(ico_path):
                self.root.iconbitmap(ico_path)
        except Exception:
            pass

        self.sfx = SoundFX()
        self.profile = PlayerProfile()
        self.result_recorded = False
        self.opponent_name = "Opponent"
        self.opponent_profile = {}
        self.opponent_address = ""
        self.last_opponent = {}
        self.pending_remote_address = ""
        self.pending_challenge_name = ""
        self.pending_challenge_id = ""
        self.friends_window = None
        self.friend_btn = None
        self.mode = None  # "AI", "LAN", or "ONLINE"
        self.ai_difficulty = "Medium"
        self.sock = None
        self.conn = None
        self.is_host = False
        self.my_color = "RED"
        self.ai_color = "BLUE"
        self.ai_after_id = None
        self.turn = "RED"
        self.selected = None
        self.chain_piece = None
        self.valid_moves = {}
        self.board = [[None for _ in range(BOARD_SIZE)] for _ in range(BOARD_SIZE)]
        self.tiles = {}
        self.game_over = False

        self.discovering = False
        self.broadcasting = False
        self.discovered_hosts = {}
        self.host_generation = 0
        self.port_mapping = None
        self.online_code = ""
        self.join_code = None
        self.share_address = ""
        self.rejected = False
        self.recv_buffer = ""

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.setup_lobby()

    def clear_window(self):
        self.close_friends()
        for widget in self.root.winfo_children():
            widget.destroy()

    def on_close(self):
        mapping = self.port_mapping
        self.port_mapping = None
        if mapping:
            worker = threading.Thread(target=close_internet_port, args=(mapping,), daemon=True)
            worker.start()
            worker.join(1.0)
        self.root.destroy()

    def stop_network(self):
        self.discovering = False
        self.broadcasting = False
        self.online_code = ""
        self.join_code = None
        self.opponent_profile = {}
        self.opponent_address = ""
        self.pending_remote_address = ""
        self.set_share_text("Host an internet game to get an address", False)
        if hasattr(self, "stop_host_btn") and self.stop_host_btn.winfo_exists():
            self.stop_host_btn.pack_forget()
        self.host_generation += 1
        mapping = self.port_mapping
        self.port_mapping = None
        if mapping:
            threading.Thread(target=close_internet_port, args=(mapping,), daemon=True).start()
        for s in (self.conn, self.sock):
            if s:
                try:
                    s.close()
                except Exception:
                    pass
        self.conn = None
        self.sock = None

    def toggle_mute(self, btn=None):
        self.sfx.muted = not self.sfx.muted
        label = "🔇 Sound: OFF" if self.sfx.muted else "🔊 Sound: ON"
        if btn:
            btn.config(text=label)
        if not self.sfx.muted:
            self.sfx.play("select")

    # ---------------- FRIENDS ----------------
    def refresh_friends_button(self):
        btn = getattr(self, "friends_btn", None)
        if btn is None or not btn.winfo_exists():
            return
        count = len(self.profile.friends)
        btn.config(text=f"FRIENDS ({count})" if count else "FRIENDS")

    def open_friends(self):
        if self.friends_window is not None and self.friends_window.winfo_exists():
            self.friends_window.deiconify()
            self.friends_window.lift()
            try:
                self.friends_window.grab_set()
            except Exception:
                pass
            return

        win = tk.Toplevel(self.root)
        self.friends_window = win
        win.title("Neon Checkers // Friends")
        win.configure(bg="#0f172a")
        win.resizable(False, False)
        win.transient(self.root)
        win.protocol("WM_DELETE_WINDOW", self.close_friends)
        try:
            win.iconbitmap(resource_path("neon_checkers_icon.ico"))
        except Exception:
            pass
        self.root.update_idletasks()
        width, height = 540, 470
        x = max(0, self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2)
        y = max(0, self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2)
        win.geometry(f"{width}x{height}+{x}+{y}")

        header = tk.Frame(win, bg="#0f172a", padx=18, pady=14)
        header.pack(fill="x")
        tk.Label(
            header, text="FRIENDS", font=("Consolas", 18, "bold"),
            fg="#c4b5fd", bg="#0f172a"
        ).pack(anchor="w")
        tk.Label(
            header, text="Players you have faced. Pick one to challenge.",
            font=("Consolas", 8), fg="#7c8ba1", bg="#0f172a"
        ).pack(anchor="w", pady=(2, 0))
        tk.Frame(win, bg="#26344f", height=1).pack(fill="x", padx=18)

        body = tk.Frame(win, bg="#0f172a", padx=18, pady=12)
        body.pack(fill="both", expand=True)

        list_frame = tk.Frame(
            body, bg="#16203a", highlightbackground="#26344f", highlightthickness=1
        )
        list_frame.pack(fill="both", expand=True)
        self.friends_scrollbar = tk.Scrollbar(
            list_frame, width=12, bg="#334155", troughcolor="#0f172a",
            activebackground="#475569", relief="flat", borderwidth=0
        )
        self.friends_list = tk.Listbox(
            list_frame, font=("Consolas", 9), bg="#0f172a", fg="#e2e8f0",
            selectbackground="#0284c7", selectforeground="white",
            relief="flat", highlightthickness=0, activestyle="none",
            yscrollcommand=self.friends_scrollbar.set
        )
        self.friends_scrollbar.config(command=self.friends_list.yview)
        self.friends_list.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        self.friends_list.bind("<<ListboxSelect>>", lambda e: self.update_friend_details())

        self.friend_details = tk.Label(
            body, text="", font=("Consolas", 8), fg="#94a3b8", bg="#0f172a",
            wraplength=480, justify="left", anchor="w"
        )
        self.friend_details.pack(fill="x", pady=(8, 6))

        address_row = tk.Frame(body, bg="#0f172a")
        address_row.pack(fill="x", pady=(0, 6))
        tk.Label(
            address_row, text="ADDRESS", font=("Consolas", 7, "bold"),
            fg="#64748b", bg="#0f172a"
        ).pack(side="left", padx=(0, 4))
        self.friend_address_entry = tk.Entry(
            address_row, font=("Consolas", 8), bg="#16203a", fg="#e2e8f0",
            insertbackground="white", relief="flat", state="disabled",
            disabledbackground="#16203a", disabledforeground="#64748b",
            highlightthickness=1, highlightbackground="#334155",
            highlightcolor="#38bdf8"
        )
        self.friend_address_entry.pack(
            side="left", expand=True, fill="x", ipady=3, padx=(0, 4)
        )
        self.save_address_btn = tk.Button(
            address_row, text="SAVE", font=("Consolas", 8, "bold"),
            bg="#334155", fg="white", activebackground="#475569",
            disabledforeground="#64748b", padx=8, pady=2, relief="flat",
            state="disabled", command=self.save_friend_address
        )
        self.save_address_btn.pack(side="right")

        buttons = tk.Frame(body, bg="#0f172a")
        buttons.pack(fill="x")
        self.challenge_btn = tk.Button(
            buttons, text="CHALLENGE", font=("Consolas", 9, "bold"),
            bg="#10b981", fg="white", activebackground="#059669",
            disabledforeground="#94a3b8", pady=5, relief="flat",
            state="disabled", command=self.challenge_friend
        )
        self.challenge_btn.pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.remove_btn = tk.Button(
            buttons, text="REMOVE", font=("Consolas", 8, "bold"),
            bg="#9f1239", fg="white", activebackground="#be123c",
            disabledforeground="#94a3b8", padx=9, pady=5, relief="flat",
            state="disabled", command=self.remove_selected_friend
        )
        self.remove_btn.pack(side="left", padx=(0, 4))
        tk.Button(
            buttons, text="CLOSE", font=("Consolas", 8, "bold"),
            bg="#334155", fg="white", activebackground="#475569",
            padx=9, pady=5, relief="flat", command=self.close_friends
        ).pack(side="right")

        tk.Label(
            body,
            text="CHALLENGE connects directly. Your friend must be hosting at the saved address.",
            font=("Consolas", 7), fg="#64748b", bg="#0f172a", anchor="w"
        ).pack(fill="x", pady=(6, 0))

        self.refresh_friends_list()
        try:
            win.grab_set()
            win.focus_force()
        except Exception:
            pass

    def close_friends(self):
        win = getattr(self, "friends_window", None)
        if win is not None:
            try:
                win.grab_release()
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass
        self.friends_window = None

    def refresh_friends_list(self):
        if not hasattr(self, "friends_list") or not self.friends_list.winfo_exists():
            return
        self.friends_list.delete(0, tk.END)
        self.friend_rows = sorted(
            self.profile.friends,
            key=lambda friend: int(friend.get("last_played") or 0),
            reverse=True
        )
        for friend in self.friend_rows:
            when = self.format_friend_time(friend.get("last_played"))
            mode = self.friend_mode_label(friend.get("mode"))
            saved = "address saved" if friend.get("address") else "no address"
            self.friends_list.insert(
                tk.END, f"{friend['name']}  ·  {mode}  ·  {saved}  ·  {when}"
            )
        count = len(self.friend_rows)
        if count:
            word = "friend" if count == 1 else "friends"
            self.friend_details.config(text=f"{count} {word}. Select one to challenge.")
        else:
            self.friend_details.config(
                text="No friends yet. Play a network game, then press ADD FRIEND during the match."
            )
        if hasattr(self, "friends_scrollbar") and self.friends_scrollbar.winfo_exists():
            if count > 8:
                self.friends_scrollbar.pack(side="right", fill="y")
            else:
                self.friends_scrollbar.pack_forget()
        if hasattr(self, "friend_address_entry") and self.friend_address_entry.winfo_exists():
            self.friend_address_entry.config(state="normal")
            self.friend_address_entry.delete(0, tk.END)
            self.friend_address_entry.config(state="disabled")
        if hasattr(self, "save_address_btn") and self.save_address_btn.winfo_exists():
            self.save_address_btn.config(state="disabled")
        self.challenge_btn.config(state="disabled")
        self.remove_btn.config(state="disabled")
        self.refresh_friends_button()

    @staticmethod
    def format_friend_time(value):
        try:
            stamp = int(value or 0)
        except (TypeError, ValueError):
            stamp = 0
        if stamp <= 0:
            return "not played"
        age = time.time() - stamp
        if age < 86400:
            return "today"
        if age < 604800:
            return "this week"
        return time.strftime("%d %b", time.localtime(stamp))

    @staticmethod
    def friend_mode_label(mode):
        if mode == "ONLINE":
            return "Internet"
        if mode == "LAN":
            return "Local Wi-Fi"
        return "Played"

    def update_friend_details(self):
        if not hasattr(self, "friends_list") or not self.friends_list.winfo_exists():
            return
        selection = self.friends_list.curselection()
        if not selection:
            return
        friend = self.friend_rows[selection[0]]
        name = friend.get("name") or "Friend"
        mode = self.friend_mode_label(friend.get("mode"))
        when = self.format_friend_time(friend.get("last_played"))
        address = (friend.get("address") or "").strip()
        if address:
            detail = f"{name}  ·  {mode}  ·  last played {when}\nSaved address: {address}"
            self.challenge_btn.config(state="normal")
        elif str(friend.get("mode") or "").upper() == "LAN":
            detail = (
                f"{name}  ·  {mode}  ·  last played {when}\n"
                f"No saved address. CHALLENGE will look for {name} on this network."
            )
            self.challenge_btn.config(state="normal")
        else:
            detail = (
                f"{name}  ·  {mode}  ·  last played {when}\n"
                f"No saved address. Paste the address {name} sends you below."
            )
            self.challenge_btn.config(state="disabled")
        self.friend_details.config(text=detail)
        if hasattr(self, "friend_address_entry") and self.friend_address_entry.winfo_exists():
            self.friend_address_entry.config(state="normal")
            self.friend_address_entry.delete(0, tk.END)
            self.friend_address_entry.insert(0, address)
        if hasattr(self, "save_address_btn") and self.save_address_btn.winfo_exists():
            self.save_address_btn.config(state="normal")
        self.remove_btn.config(state="normal")

    def save_friend_address(self):
        if not hasattr(self, "friends_list") or not self.friends_list.winfo_exists():
            return
        selection = self.friends_list.curselection()
        if not selection:
            return
        friend = self.friend_rows[selection[0]]
        raw = self.friend_address_entry.get().strip()
        parsed = split_share_target(raw)
        if not parsed:
            messagebox.showinfo(
                "Friend Address",
                "Enter an address like 192.168.1.20:5555 or 203.0.113.5:5555#CODE."
            )
            return
        host, port, code = parsed
        canonical = format_host_port(host, port)
        code = (code or "").strip().upper()
        if code:
            canonical += f"#{code}"
        mode = "LAN" if is_local_address(host) else "ONLINE"
        friend_id = friend.get("id")
        name = friend.get("name") or "Friend"
        if not self.profile.set_friend_address(friend_id, canonical, mode):
            messagebox.showinfo("Friend Address", "Could not save the address.")
            return
        self.refresh_friends_list()
        for index, candidate in enumerate(self.friend_rows):
            if candidate.get("id") == friend_id:
                self.friends_list.selection_set(index)
                self.friends_list.event_generate("<<ListboxSelect>>")
                break
        self.friend_details.config(
            text=f"Address saved for {name}. Press CHALLENGE when {name} is hosting."
        )

    def challenge_friend(self):
        if not hasattr(self, "friends_list") or not self.friends_list.winfo_exists():
            return
        selection = self.friends_list.curselection()
        if not selection:
            return
        friend = self.friend_rows[selection[0]]
        address = (friend.get("address") or "").strip()
        friend_id = str(friend.get("id") or "").strip()
        if (friend.get("mode") or "").upper() == "LAN" and friend_id:
            for ip, entry in list(self.discovered_hosts.items()):
                if len(entry) >= 3 and entry[2] == friend_id:
                    address = format_host_port(ip, TCP_PORT)
                    break
        parsed = split_share_target(address)
        name = friend.get("name") or "Friend"
        if not parsed:
            if str(friend.get("mode") or "").upper() == "LAN":
                messagebox.showinfo(
                    "Challenge",
                    f"Could not find {name} on this network. "
                    f"Ask {name} to host, then try again."
                )
            else:
                messagebox.showinfo(
                    "Challenge",
                    f"No usable address is saved for {name}. "
                    f"Paste the address {name} sends you above."
                )
            return
        if self.is_host and self.mode in ("LAN", "ONLINE"):
            if not messagebox.askyesno(
                "Stop Hosting?",
                f"Stop hosting and challenge {name}?\n\nYour current share address will stop working."
            ):
                return
            self.close_friends()
            self.setup_lobby()
        else:
            self.close_friends()
        self.root.deiconify()
        self.root.lift()
        self.connect_to_host(
            *parsed, challenge_name=name,
            challenge_target_id=str(friend.get("id") or "")
        )
        self.status_label.config(text=f"Challenging {name}...")

    def remove_selected_friend(self):
        if not hasattr(self, "friends_list") or not self.friends_list.winfo_exists():
            return
        selection = self.friends_list.curselection()
        if not selection:
            return
        friend = self.friend_rows[selection[0]]
        name = friend.get("name") or "Friend"
        if not messagebox.askyesno("Remove Friend", f"Remove {name} from your friends?"):
            return
        self.profile.remove_friend(friend.get("id"))
        self.refresh_friends_list()
        self.refresh_last_opponent_button()

    def make_menu_card(self, parent, title, subtitle, accent):
        card = tk.Frame(
            parent, bg="#16203a",
            highlightbackground="#26344f", highlightthickness=1
        )
        card.pack(fill="x", pady=(0, 12))
        tk.Frame(card, bg=accent, height=2).pack(fill="x")
        head = tk.Frame(card, bg="#16203a")
        head.pack(fill="x", padx=14, pady=(10, 0))
        tk.Label(
            head, text=title, font=("Consolas", 10, "bold"),
            fg=accent, bg="#16203a"
        ).pack(anchor="w")
        tk.Label(
            head, text=subtitle, font=("Consolas", 8),
            fg="#7c8ba1", bg="#16203a"
        ).pack(anchor="w", pady=(2, 0))
        body = tk.Frame(card, bg="#16203a")
        body.pack(fill="x", padx=14, pady=(9, 13))
        return body

    def setup_lobby(self):
        self.mode = None
        self.pending_challenge_name = ""
        self.pending_challenge_id = ""
        self.stop_network()
        self.clear_window()

        frame = tk.Frame(self.root, bg="#0f172a", padx=24, pady=18)
        frame.pack()

        header = tk.Frame(frame, bg="#0f172a")
        header.pack(fill="x")
        title_box = tk.Frame(header, bg="#0f172a")
        title_box.pack(side="left")
        tk.Label(
            title_box, text="NEON CHECKERS", font=("Consolas", 26, "bold"),
            fg="#38bdf8", bg="#0f172a"
        ).pack(anchor="w")
        tk.Label(
            title_box, text="SINGLE PLAYER   ·   LOCAL WI-FI   ·   INTERNET",
            font=("Consolas", 8, "bold"), fg="#64748b", bg="#0f172a"
        ).pack(anchor="w", pady=(1, 0))

        mute_btn = tk.Button(
            header, text="🔇 Sound: OFF" if self.sfx.muted else "🔊 Sound: ON",
            font=("Consolas", 9, "bold"),
            bg="#16203a", fg="#cbd5e1", activebackground="#334155",
            relief="flat", padx=10, pady=4
        )
        mute_btn.config(command=lambda b=mute_btn: self.toggle_mute(b))
        mute_btn.pack(side="right")

        self.friends_btn = tk.Button(
            header, text="FRIENDS", font=("Consolas", 9, "bold"),
            bg="#16203a", fg="#c4b5fd", activebackground="#334155",
            relief="flat", padx=10, pady=4, command=self.open_friends
        )
        self.friends_btn.pack(side="right", padx=(0, 6))
        self.refresh_friends_button()

        tk.Frame(frame, bg="#26344f", height=1).pack(fill="x", pady=(12, 14))

        content = tk.Frame(frame, bg="#0f172a")
        content.pack(fill="x")
        right = tk.Frame(content, bg="#0f172a")
        right.pack(side="right", fill="both", padx=(7, 0))
        left = tk.Frame(content, bg="#0f172a")
        left.pack(side="left", fill="both", expand=True, padx=(0, 7))

        local_ip = get_local_ip()

        body = self.make_menu_card(
            left, "SINGLE PLAYER", "Play against the computer.", "#4ade80"
        )
        self.diff_buttons = {}
        diff_row = tk.Frame(body, bg="#16203a")
        diff_row.pack(fill="x")
        for level in DIFFICULTY_CONFIG:
            btn = tk.Button(
                diff_row, text=level.upper(), font=("Consolas", 8, "bold"),
                pady=4, relief="flat", activebackground="#334155",
                command=lambda l=level: self.select_difficulty(l)
            )
            btn.pack(side="left", padx=2, expand=True, fill="x")
            self.diff_buttons[level] = btn
        self.select_difficulty(self.ai_difficulty)
        self.start_ai_btn = tk.Button(
            body, text="START VS AI", font=("Consolas", 10, "bold"),
            bg="#10b981", fg="white", activebackground="#059669",
            pady=7, relief="flat", command=self.start_single_player
        )
        self.start_ai_btn.pack(fill="x", pady=(9, 0))

        body = self.make_menu_card(
            left, "INTERNET PLAY",
            "Play with a friend on another network. One player hosts.",
            "#a78bfa"
        )
        self.online_host_btn = tk.Button(
            body, text="HOST INTERNET GAME (PLAY AS RED)",
            font=("Consolas", 10, "bold"),
            bg="#7c3aed", fg="white", activebackground="#6d28d9",
            pady=7, relief="flat", command=self.start_online_host
        )
        self.online_host_btn.pack(fill="x")

        tk.Frame(body, bg="#26344f", height=1).pack(fill="x", pady=(10, 8))
        tk.Label(
            body, text="JOIN A FRIEND'S GAME", font=("Consolas", 8, "bold"),
            fg="#94a3b8", bg="#16203a"
        ).pack(anchor="w")
        tk.Label(
            body, text="Paste a LAN IP or your friend's share address (#code).",
            font=("Consolas", 8), fg="#64748b", bg="#16203a"
        ).pack(anchor="w", pady=(1, 4))

        join_row = tk.Frame(body, bg="#16203a")
        join_row.pack(fill="x")
        self.ip_entry = tk.Entry(
            join_row, font=("Consolas", 9), bg="#0f172a", fg="white",
            insertbackground="white", relief="flat"
        )
        self.ip_entry.pack(side="left", expand=True, fill="x", ipady=4, padx=(0, 6))
        self.ip_entry.bind("<Return>", lambda e: self.join_direct_ip())
        tk.Button(
            join_row, text="JOIN GAME", font=("Consolas", 9, "bold"),
            bg="#0891b2", fg="white", activebackground="#0e7490",
            padx=10, pady=3, relief="flat", command=self.join_direct_ip
        ).pack(side="right")

        tk.Frame(body, bg="#26344f", height=1).pack(fill="x", pady=(10, 8))
        tk.Label(
            body, text="YOUR SHARE ADDRESS", font=("Consolas", 8, "bold"),
            fg="#94a3b8", bg="#16203a"
        ).pack(anchor="w")
        share_row = tk.Frame(body, bg="#16203a")
        share_row.pack(fill="x", pady=(3, 0))
        self.share_entry = tk.Entry(
            share_row, font=("Consolas", 9), bg="#0f172a", fg="#64748b",
            readonlybackground="#0f172a", relief="flat", state="readonly"
        )
        self.share_entry.pack(side="left", expand=True, fill="x", ipady=4, padx=(0, 6))
        self.copy_btn = tk.Button(
            share_row, text="COPY", font=("Consolas", 8, "bold"),
            bg="#334155", fg="white", activebackground="#475569",
            disabledforeground="#64748b", padx=9, pady=3,
            relief="flat", state="disabled", command=self.copy_address
        )
        self.copy_btn.pack(side="right")
        self.set_share_text("Host an internet game to get an address", False)

        body = self.make_menu_card(
            right, "PLAYER PROFILE", "Your name and match record.", "#c4b5fd"
        )
        name_row = tk.Frame(body, bg="#16203a")
        name_row.pack(fill="x")
        self.name_entry = tk.Entry(
            name_row, font=("Consolas", 10), bg="#0f172a", fg="white",
            insertbackground="white", relief="flat", width=18
        )
        self.name_entry.insert(0, self.profile.name)
        self.name_entry.pack(side="left", expand=True, fill="x", ipady=4, padx=(0, 6))
        self.name_entry.bind("<Return>", lambda e: self.save_profile_name())
        tk.Button(
            name_row, text="SAVE", font=("Consolas", 8, "bold"),
            bg="#7c3aed", fg="white", activebackground="#6d28d9",
            padx=9, pady=3, relief="flat", command=self.save_profile_name
        ).pack(side="right")
        self.profile_stats_label = tk.Label(
            body, text="", font=("Consolas", 8), fg="#a7f3d0", bg="#16203a"
        )
        self.profile_stats_label.pack(anchor="w", pady=(6, 0))
        self.update_profile_stats_label()
        tk.Label(
            body, text=f"ID {self.profile.id[:8]}", font=("Consolas", 8),
            fg="#64748b", bg="#16203a"
        ).pack(anchor="w", pady=(2, 0))

        last = self.last_opponent or {}
        last_id = str(last.get("id") or "")
        self.last_opponent_btn = None
        if last_id and not self.profile.is_friend(last_id):
            self.last_opponent_btn = tk.Button(
                body, text=f"ADD {last.get('name') or 'LAST OPPONENT'}",
                font=("Consolas", 8, "bold"),
                bg="#7c3aed", fg="white", activebackground="#6d28d9",
                disabledforeground="#a7f3d0", pady=4, relief="flat",
                command=self.add_last_opponent
            )
            self.last_opponent_btn.pack(fill="x", pady=(6, 0))

        body = self.make_menu_card(
            right, "LOCAL WI-FI", "Games on the same network.", "#38bdf8"
        )
        tk.Label(
            body, text=f"Your IP: {local_ip}", font=("Consolas", 8),
            fg="#94a3b8", bg="#16203a"
        ).pack(anchor="w")
        self.host_listbox = tk.Listbox(
            body, height=4, font=("Consolas", 9),
            bg="#0f172a", fg="#f8fafc", selectbackground="#0284c7",
            relief="flat", highlightthickness=1, highlightbackground="#334155"
        )
        self.host_listbox.pack(fill="x", pady=(6, 6))
        self.host_listbox.bind("<Double-Button-1>", lambda e: self.join_selected_host())

        lan_row = tk.Frame(body, bg="#16203a")
        lan_row.pack(fill="x")
        tk.Button(
            lan_row, text="JOIN SELECTED", font=("Consolas", 8, "bold"),
            bg="#0284c7", fg="white", activebackground="#0369a1",
            pady=4, relief="flat", command=self.join_selected_host
        ).pack(side="left", expand=True, fill="x", padx=(0, 4))
        tk.Button(
            lan_row, text="REFRESH", font=("Consolas", 8),
            bg="#334155", fg="white", activebackground="#475569",
            padx=9, pady=4, relief="flat", command=self.refresh_host_list
        ).pack(side="right")

        self.lan_host_btn = tk.Button(
            body, text="HOST LAN GAME (PLAY AS RED)", font=("Consolas", 9, "bold"),
            bg="#e11d48", fg="white", activebackground="#be123c",
            pady=6, relief="flat", command=self.start_host
        )
        self.lan_host_btn.pack(fill="x", pady=(8, 0))

        status_card = tk.Frame(
            frame, bg="#111c33", highlightbackground="#26344f", highlightthickness=1
        )
        status_card.pack(fill="x", pady=(2, 0))
        status_inner = tk.Frame(status_card, bg="#111c33")
        status_inner.pack(fill="x", padx=12, pady=7)
        self.status_label = tk.Label(
            status_inner, text="Scanning Wi-Fi for local games...",
            font=("Consolas", 9), fg="#cbd5e1", bg="#111c33",
            anchor="w", justify="left", wraplength=620
        )
        self.status_label.pack(side="left", expand=True, fill="x")
        self.stop_host_btn = tk.Button(
            status_inner, text="STOP", font=("Consolas", 8, "bold"),
            bg="#334155", fg="white", activebackground="#475569",
            padx=8, pady=3, relief="flat", command=self.cancel_hosting
        )

        self.start_udp_discovery()

    def save_profile_name(self):
        name = PlayerProfile.sanitize_name(self.name_entry.get())
        if not name:
            messagebox.showinfo("Profile Name", "Enter a name with at least one visible character.")
            return
        self.profile.name = name
        self.name_entry.delete(0, tk.END)
        self.name_entry.insert(0, name)
        saved = self.profile.save()
        self.sfx.play("select")
        if saved:
            self.status_label.config(text=f"Profile saved. You play as {name}.")
        else:
            self.status_label.config(text="Name set for this session, but the profile file could not be saved.")

    def update_profile_stats_label(self):
        if not hasattr(self, "profile_stats_label") or not self.profile_stats_label.winfo_exists():
            return
        stats = self.profile.stats
        self.profile_stats_label.config(
            text=(f"{stats['games']} games · {stats['wins']} wins · "
                  f"{stats['losses']} losses · {self.profile.win_rate:.0f}%")
        )

    def select_difficulty(self, level):
        self.ai_difficulty = level
        for name, btn in self.diff_buttons.items():
            if name == level:
                btn.config(bg=DIFFICULTY_CONFIG[name]["color"], fg="#0f172a")
            else:
                btn.config(bg="#0f172a", fg="#94a3b8")

    # ---------------- UDP LOCAL DISCOVERY ----------------
    def start_udp_discovery(self):
        self.discovering = True
        self.discovered_hosts = {}
        threading.Thread(target=self.udp_listen_loop, daemon=True).start()
        self.periodic_list_cleanup()

    def udp_listen_loop(self):
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            udp.bind(("", UDP_DISCOVERY_PORT))
            udp.settimeout(1.0)
        except Exception:
            return

        while self.discovering:
            try:
                data, addr = udp.recvfrom(1024)
                msg = json.loads(data.decode("utf-8"))
                if msg.get("game") == "NEON_CHECKERS_HOST":
                    ip = addr[0]
                    host_name = msg.get("host", "Player")
                    host_pid = str(msg.get("pid") or "")
                    self.discovered_hosts[ip] = (host_name, time.time(), host_pid)
                    self.root.after(0, self.refresh_host_list)
            except socket.timeout:
                continue
            except Exception:
                continue
        udp.close()

    def periodic_list_cleanup(self):
        if not self.discovering:
            return
        now = time.time()
        expired = [
            ip for ip, entry in self.discovered_hosts.items()
            if now - entry[1] > 4.5
        ]
        if expired:
            for ip in expired:
                del self.discovered_hosts[ip]
            self.refresh_host_list()
        self.root.after(2000, self.periodic_list_cleanup)

    def refresh_host_list(self):
        if not hasattr(self, "host_listbox") or not self.host_listbox.winfo_exists():
            return
        selected_idx = self.host_listbox.curselection()
        self.host_listbox.delete(0, tk.END)
        for ip, entry in self.discovered_hosts.items():
            name = entry[0]
            self.host_listbox.insert(tk.END, f"{name}  |  {ip}")
        if selected_idx and selected_idx[0] < self.host_listbox.size():
            self.host_listbox.selection_set(selected_idx[0])

    def start_udp_broadcast(self):
        self.broadcasting = True
        threading.Thread(target=self.udp_broadcast_loop, daemon=True).start()

    def udp_broadcast_loop(self):
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        while self.broadcasting:
            try:
                payload = json.dumps({
                    "game": "NEON_CHECKERS_HOST",
                    "host": self.profile.name,
                    "pid": self.profile.id,
                }).encode("utf-8")
                udp.sendto(payload, ("255.255.255.255", UDP_DISCOVERY_PORT))
            except Exception:
                pass
            time.sleep(1.5)
        udp.close()

    # ---------------- SINGLE PLAYER MODE ----------------
    def choose_random_ai_colors(self):
        self.my_color = random.choice(("RED", "BLUE"))
        self.ai_color = "RED" if self.my_color == "BLUE" else "BLUE"

    @staticmethod
    def ai_side_message(my_color):
        if my_color == "RED":
            return "You are RED and you move first."
        return "You are BLUE and you move second. The AI starts."

    def refresh_ai_role_display(self):
        if hasattr(self, "mode_label") and self.mode_label.winfo_exists():
            self.mode_label.config(
                fg="#fb7185" if self.my_color == "RED" else "#38bdf8"
            )
        self.update_mode_label()

    def schedule_ai_turn(self, delay=None):
        if self.ai_after_id is not None:
            try:
                self.root.after_cancel(self.ai_after_id)
            except Exception:
                pass
            self.ai_after_id = None
        if self.mode != "AI" or self.game_over or self.turn != self.ai_color:
            return
        if delay is None:
            delay = 380 if self.ai_difficulty in ("Easy", "Medium") else 450
        self.ai_after_id = self.root.after(delay, self.run_scheduled_ai_turn)

    def run_scheduled_ai_turn(self):
        self.ai_after_id = None
        self.ai_take_turn()

    def start_single_player(self):
        self.sfx.play("select")
        self.stop_network()
        self.mode = "AI"
        self.choose_random_ai_colors()
        self.init_game_state()
        self.build_game_ui()
        self.update_status(
            f"Single Player ({self.ai_difficulty} AI) started! {self.ai_side_message(self.my_color)}"
        )
        self.schedule_ai_turn(700)

    # ---------------- LAN & INTERNET HOST / CLIENT ----------------
    def create_listener(self, port):
        if socket.has_ipv6:
            try:
                sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                    sock.bind(("::", port))
                    sock.listen(1)
                    return sock
                except Exception:
                    sock.close()
            except Exception:
                pass
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", port))
        sock.listen(1)
        return sock

    def show_stop_hosting(self):
        if hasattr(self, "stop_host_btn") and self.stop_host_btn.winfo_exists():
            self.stop_host_btn.pack(side="right", padx=(8, 0))
        for name in ("start_ai_btn", "online_host_btn", "lan_host_btn"):
            btn = getattr(self, name, None)
            if btn is not None and btn.winfo_exists():
                btn.config(
                    state="disabled", bg="#334155",
                    disabledforeground="#94a3b8", activebackground="#334155"
                )

    def start_host(self):
        self.sfx.play("select")
        self.stop_network()
        self.rejected = False
        self.mode = "LAN"
        self.is_host = True
        self.my_color = "RED"
        self.opponent_name = "Player 2"
        generation = self.host_generation
        self.status_label.config(
            text=f"Hosting as {self.profile.name} on {get_local_ip()} — Waiting for Player 2..."
        )
        self.show_stop_hosting()
        threading.Thread(target=self.lan_host_worker, args=(generation,), daemon=True).start()

    def lan_host_worker(self, generation):
        try:
            sock = self.create_listener(TCP_PORT)
        except OSError as e:
            if generation == self.host_generation and self.mode == "LAN":
                message = str(e)
                self.root.after(0, lambda: messagebox.showerror("Host Error", message))
                self.root.after(0, lambda: self.status_label.config(
                    text="Could not host. TCP port 5555 may already be in use."
                ))
            return
        if generation != self.host_generation:
            sock.close()
            return
        self.sock = sock
        self.start_udp_broadcast()
        self.host_listen(generation, sock)

    def start_online_host(self):
        self.sfx.play("select")
        self.stop_network()
        self.profile.ensure_friend_code()
        self.online_code = self.profile.friend_code
        self.rejected = False
        self.mode = "ONLINE"
        self.is_host = True
        self.my_color = "RED"
        self.opponent_name = "Player 2"
        generation = self.host_generation
        self.set_share_text("Opening router port...", False)
        self.status_label.config(
            text="Opening a port for internet play. This can take a few seconds..."
        )
        self.show_stop_hosting()
        threading.Thread(target=self.online_host_worker, args=(generation,), daemon=True).start()

    def online_host_worker(self, generation):
        try:
            sock = self.create_listener(TCP_PORT)
        except OSError:
            self.root.after(0, lambda g=generation: self.online_host_failed(
                "Could not open TCP port 5555. Another program may be using it.", g
            ))
            return
        if generation != self.host_generation:
            sock.close()
            return
        self.sock = sock

        mapping = None
        try:
            mapping = open_internet_port(TCP_PORT)
        except Exception:
            mapping = None
        if generation != self.host_generation:
            if mapping:
                close_internet_port(mapping)
            sock.close()
            return
        if mapping:
            self.port_mapping = mapping

        external_port = (mapping or {}).get("port", TCP_PORT)
        mapping_ip = (mapping or {}).get("ip", "")
        if is_global_ipv4(mapping_ip):
            mapped_ipv4 = True
            public_ip = mapping_ip
        else:
            mapped_ipv4 = False
            try:
                public_ip = stun_public_ip()
            except Exception:
                public_ip = None
        ipv6_ip = None
        if not mapped_ipv4:
            try:
                ipv6_ip = get_global_ipv6()
            except Exception:
                ipv6_ip = None
        if generation != self.host_generation:
            return

        suffix = f"#{self.online_code}" if self.online_code else ""
        if mapped_ipv4:
            address = format_host_port(public_ip, external_port) + suffix
            address_args = (address, True, generation, False, "")
            self.root.after(0, lambda a=address_args: self.show_online_address(*a))
        elif ipv6_ip:
            address = format_host_port(ipv6_ip, TCP_PORT) + suffix
            fallback = ""
            if public_ip and is_global_ipv4(public_ip):
                fallback = format_host_port(public_ip, TCP_PORT) + suffix
            address_args = (address, False, generation, True, fallback)
            self.root.after(0, lambda a=address_args: self.show_online_address(*a))
        elif public_ip and is_global_ipv4(public_ip):
            address = format_host_port(public_ip, TCP_PORT) + suffix
            address_args = (address, False, generation, False, "")
            self.root.after(0, lambda a=address_args: self.show_online_address(*a))
        else:
            self.root.after(0, lambda g=generation: self.show_online_help(g))

        self.host_listen(generation, sock)

    def online_host_failed(self, text, generation):
        if generation != self.host_generation or self.mode != "ONLINE":
            return
        self.set_share_text("TCP port 5555 is busy", False)
        self.status_label.config(text=text)
        messagebox.showerror("Internet Host", text)

    def show_online_address(self, address, mapped, generation, via_ipv6=False, ipv4_fallback=""):
        if generation != self.host_generation or self.mode != "ONLINE":
            return
        self.set_share_text(address, True)
        self.show_stop_hosting()
        if via_ipv6:
            text = (
                "Internet game open (IPv6). Both players need IPv6. "
                "Allow Neon Checkers in Windows Firewall. Use COPY for the share address. "
            )
            if ipv4_fallback:
                text += f"No IPv6? Forward TCP 5555 and use {ipv4_fallback}. "
            self.status_label.config(text=text + "Waiting for Player 2...")
        elif mapped:
            self.status_label.config(
                text="Internet game open. Allow Neon Checkers in Windows Firewall if asked. Use COPY for the share address. Waiting for Player 2..."
            )
        else:
            self.status_label.config(
                text="Router did not open the port. Forward TCP 5555 and allow Neon Checkers in Windows Firewall. Use COPY for the share address. Waiting for Player 2..."
            )

    def show_online_help(self, generation):
        if generation != self.host_generation or self.mode != "ONLINE":
            return
        code = self.online_code or "------"
        self.set_share_text(f"Game code: {code}", True)
        self.show_stop_hosting()
        self.status_label.config(
            text=f"Could not find your public address. Forward TCP 5555, then share your public IP, port 5555, and code {code}."
        )
        messagebox.showinfo(
            "Internet Play Setup",
            "Automatic router setup did not work.\n\n"
            "1. Open TCP port 5555 on your router to this computer.\n"
            "2. Allow Neon Checkers in Windows Firewall.\n"
            f"3. Send your public IP, port 5555, and this game code to your friend: {code}\n\n"
            "You can find your public IP in your router page or at whatismyipaddress.com."
        )

    def cancel_hosting(self):
        self.sfx.play("select")
        self.setup_lobby()

    def set_share_text(self, text, copyable=False):
        self.share_address = text if copyable else ""
        if hasattr(self, "share_entry") and self.share_entry.winfo_exists():
            self.share_entry.config(state="normal", fg="#e2e8f0" if copyable else "#64748b")
            self.share_entry.delete(0, tk.END)
            self.share_entry.insert(0, text)
            self.share_entry.config(state="readonly")
        if hasattr(self, "copy_btn") and self.copy_btn.winfo_exists():
            self.copy_btn.config(state="normal" if copyable else "disabled")

    def copy_address(self):
        if not self.share_address:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.share_address)
        self.sfx.play("select")
        self.status_label.config(
            text=f"Copied {self.share_address}. Send it to your friend."
        )

    def close_connection(self):
        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass
        self.conn = None
        self.recv_buffer = ""

    def read_client_hello(self):
        self.recv_buffer = ""
        try:
            self.conn.settimeout(HOST_HELLO_TIMEOUT)
            buffer = b""
            while len(buffer) < 16384:
                chunk = self.conn.recv(4096)
                if not chunk:
                    return None
                buffer += chunk
                if b"\n" in buffer:
                    line, rest = buffer.split(b"\n", 1)
                    hello = json.loads(line.decode("utf-8"))
                    if not isinstance(hello, dict):
                        return None
                    self.recv_buffer = rest.decode("utf-8", "ignore")
                    return hello
        except Exception:
            return None
        finally:
            try:
                if self.conn:
                    self.conn.settimeout(None)
            except Exception:
                pass
        return None

    def host_listen(self, generation, sock):
        try:
            while generation == self.host_generation:
                self.conn, _ = sock.accept()
                if generation != self.host_generation:
                    self.close_connection()
                    return
                hello = self.read_client_hello()
                if generation != self.host_generation:
                    self.close_connection()
                    return
                if not hello or hello.get("type") != "HELLO":
                    self.close_connection()
                    continue
                info = hello.get("profile")
                if not isinstance(info, dict):
                    info = {}
                client_id = str(info.get("id") or "").strip()
                target_id = str(hello.get("target_id") or "").strip()
                saved_challenge = bool(target_id) and target_id == self.profile.id
                known_guest = bool(client_id) and self.profile.is_friend(client_id)
                if self.mode == "ONLINE":
                    client_code = str(hello.get("code") or "").strip().upper()
                    if not online_challenge_allowed(
                        self.online_code, client_code, target_id,
                        self.profile.id, client_id, known_guest
                    ):
                        self.send_data({
                            "type": "REJECT",
                            "reason": "Wrong share code. Get the address from the host again."
                        })
                        time.sleep(0.15)
                        self.close_connection()
                        continue
                self.opponent_name = PlayerProfile.sanitize_name(info.get("name")) or "Player 2"
                self.opponent_profile = info
                self.opponent_address = ""
                try:
                    peer_ip = self.conn.getpeername()[0]
                except Exception:
                    peer_ip = ""
                if peer_ip:
                    try:
                        peer = ipaddress.ip_address(peer_ip)
                        if isinstance(peer, ipaddress.IPv6Address) and peer.ipv4_mapped:
                            peer_ip = str(peer.ipv4_mapped)
                    except ValueError:
                        pass
                if self.mode == "LAN" and peer_ip:
                    self.opponent_address = format_host_port(peer_ip, TCP_PORT)
                self.broadcasting = False
                self.remember_last_opponent()
                self.note_known_friend()

                self.init_game_state()
                self.send_data({
                    "type": "INIT",
                    "board": self.board,
                    "tiles": {f"{r},{c}": k for (r, c), k in self.tiles.items()},
                    "turn": self.turn,
                    "profile": self.profile.network_info()
                })
                self.root.after(0, self.build_game_ui)
                self.root.after(0, lambda: self.append_chat(
                    "SYSTEM", f"{self.opponent_name} connected!"
                ))
                self.receive_loop(self.recv_buffer)
                return
        except Exception as e:
            self.broadcasting = False
            if generation == self.host_generation and self.mode in ("LAN", "ONLINE"):
                message = str(e)
                self.root.after(0, lambda: messagebox.showerror("Host Error", message))

    def join_blocked_while_hosting(self):
        if self.is_host and self.mode in ("LAN", "ONLINE"):
            messagebox.showinfo(
                "Hosting",
                "You are hosting. Press STOP in the status bar first, then join a game."
            )
            return True
        return False

    def join_selected_host(self):
        if self.join_blocked_while_hosting():
            return
        sel = self.host_listbox.curselection()
        if not sel:
            messagebox.showinfo("Select Game", "Please click a hosted game from the list first.")
            return
        entry_text = self.host_listbox.get(sel[0])
        host_ip = entry_text.split("|")[-1].strip()
        self.connect_to_host(host_ip, TCP_PORT, None)

    def join_direct_ip(self):
        if self.join_blocked_while_hosting():
            return
        parsed = split_share_target(self.ip_entry.get())
        if not parsed:
            messagebox.showinfo(
                "Join Address",
                "Enter an address like 192.168.1.20 or 203.0.113.5:5555#CODE."
            )
            return
        self.connect_to_host(*parsed)

    def connect_to_host(
        self, host_ip, port=TCP_PORT, code=None, challenge_name="",
        challenge_target_id=""
    ):
        self.sfx.play("select")
        self.stop_network()
        self.join_code = (code or "").strip().upper() or None
        self.rejected = False
        self.pending_challenge_name = challenge_name or ""
        self.pending_challenge_id = str(challenge_target_id or "").strip()
        self.opponent_profile = {}
        self.opponent_address = ""
        self.pending_remote_address = format_host_port(host_ip, port)
        if self.join_code:
            self.pending_remote_address += f"#{self.join_code}"
        self.mode = "LAN" if is_local_address(host_ip) else "ONLINE"
        self.is_host = False
        self.my_color = "BLUE"
        shown = format_host_port(host_ip, port)
        self.status_label.config(text=f"Connecting to {shown}...")
        threading.Thread(target=self.client_connect, args=(host_ip, port), daemon=True).start()

    def show_connect_error(self, message, challenge=""):
        if challenge:
            messagebox.showerror(
                "Challenge Failed",
                f"Could not reach {challenge}. Ask them to host a game, then try again."
            )
            self.status_label.config(
                text=f"Could not reach {challenge}. Ask them to host and share an address."
            )
            self.pending_challenge_name = ""
            self.pending_challenge_id = ""
        else:
            messagebox.showerror("Connection Error", message)
            self.status_label.config(text="Connection failed.")

    def client_connect(self, host_ip, port):
        try:
            self.conn = socket.create_connection((host_ip, port), timeout=8)
            self.send_data({
                "type": "HELLO",
                "profile": self.profile.network_info(),
                "code": self.join_code,
                "target_id": self.pending_challenge_id
            })
            self.receive_loop()
        except Exception as e:
            message = str(e)
            challenge = self.pending_challenge_name
            self.root.after(0, lambda m=message, c=challenge: self.show_connect_error(m, c))

    def send_data(self, payload):
        if self.conn:
            try:
                msg = json.dumps(payload) + "\n"
                self.conn.sendall(msg.encode("utf-8"))
            except Exception:
                pass

    def receive_loop(self, buffer=""):
        while True:
            try:
                data = self.conn.recv(4096).decode("utf-8")
                if not data:
                    break
                buffer += data
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    if line.strip():
                        msg = json.loads(line)
                        if msg.get("type") == "REJECT":
                            self.rejected = True
                        self.root.after(0, lambda m=msg: self.handle_network_msg(m))
            except Exception:
                break
        if self.mode in ("LAN", "ONLINE") and not self.rejected:
            self.root.after(0, lambda: messagebox.showinfo("Disconnected", "Opponent disconnected."))
            self.root.after(0, self.setup_lobby)

    def handle_network_msg(self, msg):
        mtype = msg.get("type")
        if mtype == "REJECT":
            reason = msg.get("reason", "The host did not accept the connection.")
            challenge = self.pending_challenge_name
            if challenge:
                reason += f" The saved address for {challenge} may be out of date."
            messagebox.showerror("Join Failed", reason)
            self.pending_challenge_name = ""
            self.pending_challenge_id = ""
            self.setup_lobby()
            return
        if mtype == "INIT":
            self.board = msg["board"]
            self.tiles = {tuple(map(int, k.split(","))): v for k, v in msg["tiles"].items()}
            self.turn = msg["turn"]
            info = msg.get("profile")
            if not isinstance(info, dict):
                info = {}
            self.opponent_profile = info
            raw_address = self.pending_remote_address or ""
            base_address, _, saved_code = raw_address.partition("#")
            host_code = str(info.get("friend_code") or "").strip().upper()
            if base_address:
                if self.mode == "ONLINE":
                    code = host_code or saved_code.strip().upper()
                    self.opponent_address = (
                        f"{base_address}#{code}" if code else base_address
                    )
                else:
                    self.opponent_address = base_address
            else:
                self.opponent_address = ""
            self.pending_remote_address = ""
            self.pending_challenge_name = ""
            self.pending_challenge_id = ""
            self.opponent_name = PlayerProfile.sanitize_name(info.get("name")) or "Host"
            self.selected = None
            self.chain_piece = None
            self.valid_moves = {}
            self.game_over = False
            self.result_recorded = False
            self.remember_last_opponent()
            self.note_known_friend()
            self.build_game_ui()
            self.append_chat("SYSTEM", f"Connected to {self.opponent_name}!")
        elif mtype == "SYNC":
            self.board = msg["board"]
            self.tiles = {tuple(map(int, k.split(","))): v for k, v in msg["tiles"].items()}
            self.turn = msg["turn"]
            self.chain_piece = tuple(msg["chain_piece"]) if msg.get("chain_piece") else None
            self.selected = None
            self.valid_moves = {}
            if msg.get("sfx"):
                self.sfx.play(msg["sfx"])
            self.draw_board()
            self.update_status(msg.get("event", ""))
            self.check_winner()
        elif mtype == "CHAT":
            sender = msg.get("sender", "OPPONENT")
            text = msg.get("text", "")
            self.sfx.play("chat")
            self.append_chat(sender, text)
        elif mtype == "REMATCH_REQ":
            if messagebox.askyesno("Rematch Request", "Opponent wants a rematch! Accept?"):
                self.init_game_state()
                self.send_data({
                    "type": "REMATCH_START",
                    "board": self.board,
                    "tiles": {f"{r},{c}": k for (r, c), k in self.tiles.items()},
                    "turn": self.turn
                })
                self.reset_local_board_view("Rematch started!")
                self.append_chat("SYSTEM", "Rematch started!")
        elif mtype == "REMATCH_START":
            self.board = msg["board"]
            self.tiles = {tuple(map(int, k.split(","))): v for k, v in msg["tiles"].items()}
            self.turn = msg["turn"]
            self.reset_local_board_view("Rematch started!")
            self.append_chat("SYSTEM", "Rematch accepted!")

    # ---------------- REMATCH LOGIC ----------------
    def request_rematch(self):
        self.sfx.play("select")
        if self.mode == "AI":
            self.choose_random_ai_colors()
            self.init_game_state()
            self.refresh_ai_role_display()
            self.reset_local_board_view(
                f"Rematch vs {self.ai_difficulty} AI started! {self.ai_side_message(self.my_color)}"
            )
            self.schedule_ai_turn(700)
        elif self.mode in ("LAN", "ONLINE"):
            self.send_data({"type": "REMATCH_REQ"})
            self.update_status("Rematch request sent to opponent...")
            self.append_chat("SYSTEM", "Sent rematch request...")

    def reset_local_board_view(self, status_msg):
        self.selected = None
        self.chain_piece = None
        self.valid_moves = {}
        self.game_over = False
        self.result_recorded = False
        self.draw_board()
        self.update_status(status_msg)

    # ---------------- GAME BOARD & RULES ----------------
    def init_game_state(self):
        self.board = [[None for _ in range(BOARD_SIZE)] for _ in range(BOARD_SIZE)]
        self.tiles = {}
        self.turn = "RED"
        self.selected = None
        self.chain_piece = None
        self.valid_moves = {}
        self.game_over = False
        self.result_recorded = False

        for r in range(BOARD_SIZE):
            for c in range(BOARD_SIZE):
                if (r + c) % 2 == 1:
                    if r < 3:
                        self.board[r][c] = {"color": "BLUE", "king": False, "shield": False}
                    elif r > 4:
                        self.board[r][c] = {"color": "RED", "king": False, "shield": False}
        self.spawn_powerups(6)

    def spawn_powerups(self, count):
        empty_dark = [
            (r, c) for r in range(BOARD_SIZE) for c in range(BOARD_SIZE)
            if (r + c) % 2 == 1 and self.board[r][c] is None and (r, c) not in self.tiles
        ]
        random.shuffle(empty_dark)
        keys = list(POWERUPS.keys())
        for pos in empty_dark[:count]:
            self.tiles[pos] = random.choice(keys)

    def build_game_ui(self):
        self.clear_window()
        main = tk.Frame(self.root, bg="#0f172a", padx=18, pady=18)
        main.pack()

        self.canvas = tk.Canvas(
            main, width=BOARD_SIZE * TILE_SIZE, height=BOARD_SIZE * TILE_SIZE,
            bg="#1e293b", highlightthickness=2, highlightbackground="#38bdf8"
        )
        self.canvas.pack(side="left")
        self.canvas.bind("<Button-1>", self.on_board_click)

        side = tk.Frame(main, bg="#0f172a", padx=16, width=285)
        side.pack(side="right", fill="y")

        role_color = "#fb7185" if self.my_color == "RED" else "#38bdf8"
        self.mode_label = tk.Label(
            side, text="", font=("Consolas", 13, "bold"),
            fg=role_color, bg="#0f172a"
        )
        self.mode_label.pack(anchor="w")
        self.update_mode_label()

        self.turn_label = tk.Label(
            side, text="", font=("Consolas", 12, "bold"), fg="#facc15", bg="#0f172a"
        )
        self.turn_label.pack(anchor="w", pady=(3, 6))

        self.friend_btn = None
        if self.mode in ("LAN", "ONLINE") and str((self.opponent_profile or {}).get("id") or "").strip():
            self.friend_btn = tk.Button(
                side, text="ADD FRIEND", font=("Consolas", 9, "bold"),
                bg="#7c3aed", fg="white", activebackground="#6d28d9",
                pady=4, relief="flat", command=self.add_current_opponent
            )
            self.friend_btn.pack(fill="x", pady=(0, 6))
            self.update_friend_button()

        self.event_label = tk.Label(
            side, text="Match started!", font=("Consolas", 9), fg="#a7f3d0",
            bg="#1e293b", wraplength=255, justify="left", padx=8, pady=6
        )
        self.event_label.pack(fill="x", pady=(0, 6))

        # Move Highlight Color Legend
        legend_row = tk.Frame(side, bg="#0f172a")
        legend_row.pack(fill="x", pady=(0, 6))

        move_swatch = tk.Frame(legend_row, bg="#065f46", width=12, height=12, highlightthickness=1, highlightbackground="#34d399")
        move_swatch.pack(side="left", padx=(0, 5))
        tk.Label(legend_row, text="Move", font=("Consolas", 8, "bold"), fg="#6ee7b7", bg="#0f172a").pack(side="left", padx=(0, 14))

        cap_swatch = tk.Frame(legend_row, bg="#7f1d1d", width=12, height=12, highlightthickness=1, highlightbackground="#fb923c")
        cap_swatch.pack(side="left", padx=(0, 5))
        tk.Label(legend_row, text="Capture Jump", font=("Consolas", 8, "bold"), fg="#fdba74", bg="#0f172a").pack(side="left")

        # Optional button to stop a multi-jump chain early
        self.end_chain_btn = tk.Button(
            side, text="⏹ END MULTI-JUMP (PASS TURN)", font=("Consolas", 9, "bold"),
            bg="#ea580c", fg="white", activebackground="#c2410c",
            pady=5, relief="flat", command=self.end_chain_turn
        )

        tk.Label(
            side, text="POWER-UP TILES", font=("Consolas", 10, "bold"),
            fg="#e2e8f0", bg="#0f172a"
        ).pack(anchor="w", pady=(2, 4))

        for key, info in POWERUPS.items():
            box = tk.Frame(side, bg="#1e293b", padx=7, pady=3)
            box.pack(fill="x", pady=2)
            tk.Label(
                box, text=f"{info['symbol']} {info['desc']}", font=("Consolas", 8),
                fg=info["color"], bg="#1e293b", wraplength=245, justify="left"
            ).pack(anchor="w")

        # In-Game chat box (shown during LAN and internet games)
        if self.mode in ("LAN", "ONLINE"):
            tk.Label(
                side, text="MATCH CHAT", font=("Consolas", 10, "bold"),
                fg="#38bdf8", bg="#0f172a"
            ).pack(anchor="w", pady=(8, 3))

            chat_frame = tk.Frame(side, bg="#1e293b", padx=4, pady=4)
            chat_frame.pack(fill="x")

            self.chat_log = tk.Text(
                chat_frame, height=6, width=32, font=("Consolas", 8),
                bg="#0f172a", fg="#e2e8f0", relief="flat", state="disabled", wrap="word"
            )
            self.chat_log.pack(fill="x", pady=(0, 4))
            self.chat_log.tag_config("RED", foreground="#fb7185")
            self.chat_log.tag_config("BLUE", foreground="#38bdf8")
            self.chat_log.tag_config("SYSTEM", foreground="#facc15")

            chat_input_row = tk.Frame(chat_frame, bg="#1e293b")
            chat_input_row.pack(fill="x")

            self.chat_entry = tk.Entry(
                chat_input_row, font=("Consolas", 9),
                bg="#0f172a", fg="white", insertbackground="white", relief="flat"
            )
            self.chat_entry.pack(side="left", expand=True, fill="x", ipady=3, padx=(0, 4))
            self.chat_entry.bind("<Return>", lambda e: self.send_chat_message())

            tk.Button(
                chat_input_row, text="SEND", font=("Consolas", 8, "bold"),
                bg="#0284c7", fg="white", activebackground="#0369a1",
                padx=8, pady=2, relief="flat", command=self.send_chat_message
            ).pack(side="right")

        # Bottom Controls
        controls = tk.Frame(side, bg="#0f172a")
        controls.pack(side="bottom", fill="x", pady=(8, 0))

        row1 = tk.Frame(controls, bg="#0f172a")
        row1.pack(fill="x", pady=(0, 4))

        tk.Button(
            row1, text="🔄 REMATCH", font=("Consolas", 9, "bold"),
            bg="#0284c7", fg="white", activebackground="#0369a1",
            pady=5, relief="flat", command=self.request_rematch
        ).pack(side="left", expand=True, fill="x", padx=(0, 3))

        side_mute_btn = tk.Button(
            row1,
            text="🔇 OFF" if self.sfx.muted else "🔊 ON",
            font=("Consolas", 9, "bold"),
            bg="#1e293b", fg="#cbd5e1", activebackground="#334155",
            width=7, pady=5, relief="flat"
        )
        side_mute_btn.config(command=lambda b=side_mute_btn: self.toggle_mute_compact(b))
        side_mute_btn.pack(side="right", padx=(3, 0))

        tk.Button(
            controls, text="← BACK TO MENU", font=("Consolas", 9, "bold"),
            bg="#334155", fg="white", activebackground="#475569",
            pady=5, relief="flat", command=self.setup_lobby
        ).pack(fill="x")

        self.draw_board()
        self.update_status("Match started!")

    def update_mode_label(self):
        if not hasattr(self, "mode_label") or not self.mode_label.winfo_exists():
            return
        if self.mode == "AI":
            text = f"VS AI ({self.ai_difficulty.upper()}) · YOU: {self.my_color}"
        elif self.mode == "ONLINE":
            text = f"ONLINE // {self.my_color} vs {self.opponent_name}"
        else:
            text = f"LAN // {self.my_color} vs {self.opponent_name}"
        self.mode_label.config(text=text)

    def remember_last_opponent(self):
        info = self.opponent_profile or {}
        fid = str(info.get("id") or "").strip()
        if not fid:
            return
        self.last_opponent = {
            "id": fid,
            "name": self.opponent_name or "Opponent",
            "address": self.opponent_address or "",
            "mode": self.mode if self.mode in ("LAN", "ONLINE") else "",
        }

    def note_known_friend(self):
        info = self.opponent_profile or {}
        fid = str(info.get("id") or "").strip()
        if not fid or not self.profile.is_friend(fid):
            return
        if self.opponent_address:
            self.profile.touch_friend(
                fid, self.opponent_name, self.opponent_address, self.mode
            )
        else:
            self.profile.touch_friend(fid, self.opponent_name)

    def update_friend_button(self):
        btn = getattr(self, "friend_btn", None)
        if btn is None or not btn.winfo_exists():
            return
        fid = str((self.opponent_profile or {}).get("id") or "").strip()
        if fid and self.profile.is_friend(fid):
            btn.config(
                text="FRIEND", state="disabled", bg="#334155",
                disabledforeground="#a7f3d0"
            )
        else:
            btn.config(
                text="ADD FRIEND", state="normal", bg="#7c3aed",
                fg="white", activebackground="#6d28d9"
            )

    def add_current_opponent(self):
        if self.mode not in ("LAN", "ONLINE"):
            return
        info = self.opponent_profile or {}
        fid = str(info.get("id") or "").strip()
        if not fid:
            messagebox.showinfo(
                "Friends", "This opponent has no profile ID, so the friend cannot be saved."
            )
            return
        name = self.opponent_name or "Opponent"
        if not self.profile.add_friend(fid, name, self.opponent_address, self.mode):
            messagebox.showinfo("Friends", "Could not save your friend list.")
            return
        self.update_friend_button()
        self.append_chat("SYSTEM", f"Added {name} to friends.")
        self.sfx.play("select")

    def refresh_last_opponent_button(self):
        btn = getattr(self, "last_opponent_btn", None)
        if btn is None or not btn.winfo_exists():
            return
        last = self.last_opponent or {}
        last_id = str(last.get("id") or "")
        if last_id and not self.profile.is_friend(last_id):
            btn.config(
                text=f"ADD {last.get('name') or 'LAST OPPONENT'}",
                state="normal", bg="#7c3aed", fg="white",
                activebackground="#6d28d9"
            )
        else:
            btn.config(
                text="FRIEND", state="disabled", bg="#334155",
                disabledforeground="#a7f3d0"
            )

    def add_last_opponent(self):
        last = self.last_opponent or {}
        fid = str(last.get("id") or "").strip()
        if not fid:
            return
        name = last.get("name") or "Opponent"
        if not self.profile.is_friend(fid):
            if not self.profile.add_friend(
                fid, name, last.get("address") or "", last.get("mode") or ""
            ):
                messagebox.showinfo("Friends", "Could not save your friend list.")
                return
        self.refresh_last_opponent_button()
        self.refresh_friends_button()
        self.status_label.config(
            text=f"Added {name} to friends. Open FRIENDS to challenge them."
        )

    def toggle_mute_compact(self, btn):
        self.sfx.muted = not self.sfx.muted
        btn.config(text="🔇 OFF" if self.sfx.muted else "🔊 ON")
        if not self.sfx.muted:
            self.sfx.play("select")

    def append_chat(self, sender, text):
        if not hasattr(self, "chat_log") or not self.chat_log.winfo_exists():
            return
        self.chat_log.config(state="normal")
        tag = sender if sender in ("RED", "BLUE") else "SYSTEM"
        self.chat_log.insert(tk.END, f"[{sender}] ", tag)
        self.chat_log.insert(tk.END, f"{text}\n")
        self.chat_log.see(tk.END)
        self.chat_log.config(state="disabled")

    def send_chat_message(self):
        if not hasattr(self, "chat_entry"):
            return
        text = self.chat_entry.get().strip()
        if not text:
            return
        self.chat_entry.delete(0, tk.END)
        self.append_chat(self.my_color, text)
        self.send_data({"type": "CHAT", "sender": self.my_color, "text": text})

    def update_status(self, event_text=""):
        if hasattr(self, "end_chain_btn") and self.end_chain_btn.winfo_exists():
            if not self.game_over and self.turn == self.my_color and self.chain_piece:
                self.end_chain_btn.pack(fill="x", pady=(0, 6))
            else:
                self.end_chain_btn.pack_forget()

        if self.game_over:
            self.turn_label.config(text="🏁 MATCH FINISHED", fg="#38bdf8")
        elif self.turn == self.my_color:
            if self.chain_piece:
                self.turn_label.config(text="🔥 MULTI-JUMP (OPTIONAL)", fg="#fb923c")
            else:
                self.turn_label.config(text="▶ YOUR TURN", fg="#4ade80")
        else:
            label = f"🤖 AI ({self.ai_difficulty})..." if self.mode == "AI" else "⏳ OPPONENT'S TURN"
            self.turn_label.config(text=label, fg="#facc15")

        if event_text:
            self.event_label.config(text=event_text)

    def draw_board(self):
        self.canvas.delete("all")
        for r in range(BOARD_SIZE):
            for c in range(BOARD_SIZE):
                dr = r if self.my_color == "RED" else (BOARD_SIZE - 1 - r)
                dc = c if self.my_color == "RED" else (BOARD_SIZE - 1 - c)

                x1, y1 = dc * TILE_SIZE, dr * TILE_SIZE
                x2, y2 = x1 + TILE_SIZE, y1 + TILE_SIZE
                cx, cy = x1 + TILE_SIZE / 2, y1 + TILE_SIZE / 2

                is_dark = (r + c) % 2 == 1
                bg = "#1e293b" if is_dark else "#0f172a"
                tile_outline = "#334155"
                outline_w = 1
                move_kind = None  # "MOVE" or "CAPTURE"

                if self.selected == (r, c) or self.chain_piece == (r, c):
                    bg = "#334155"
                    tile_outline = "#38bdf8"
                    outline_w = 2
                elif (r, c) in self.valid_moves:
                    if self.valid_moves[(r, c)] is not None:
                        # Capture jump tile: crimson/amber highlight
                        bg = "#7f1d1d"
                        tile_outline = "#fb923c"
                        outline_w = 2
                        move_kind = "CAPTURE"
                    else:
                        # Standard diagonal move tile: emerald green highlight
                        bg = "#065f46"
                        tile_outline = "#34d399"
                        outline_w = 2
                        move_kind = "MOVE"

                self.canvas.create_rectangle(
                    x1, y1, x2, y2, fill=bg, outline=tile_outline, width=outline_w
                )

                # Subtle center marker to reinforce move vs capture distinction
                if move_kind == "MOVE" and (r, c) not in self.tiles:
                    self.canvas.create_oval(
                        cx - 6, cy - 6, cx + 6, cy + 6,
                        fill="#34d399", outline=""
                    )
                elif move_kind == "CAPTURE" and (r, c) not in self.tiles:
                    self.canvas.create_oval(
                        cx - 9, cy - 9, cx + 9, cy + 9,
                        outline="#fb923c", width=2, dash=(3, 2)
                    )

                # Draw centered power-up tile icon with custom vector/canvas graphics for exact centering
                if (r, c) in self.tiles:
                    ptype = self.tiles[(r, c)]
                    p = POWERUPS[ptype]
                    self.draw_centered_powerup(cx, cy, ptype, p)

                piece = self.board[r][c]
                if piece:
                    pad = 12
                    fill = "#e11d48" if piece["color"] == "RED" else "#0284c7"
                    outline = "#38bdf8" if piece["shield"] else ("#fda4af" if piece["color"] == "RED" else "#7dd3fc")
                    width = 4 if piece["shield"] else 2
                    self.canvas.create_oval(
                        x1 + pad, y1 + pad, x2 - pad, y2 - pad,
                        fill=fill, outline=outline, width=width
                    )
                    if piece["king"]:
                        self.canvas.create_text(
                            cx, cy,
                            text="👑", font=("Segoe UI Emoji", 18), fill="#facc15", anchor="center"
                        )
                    elif piece["shield"]:
                        self.draw_shield_badge(cx, cy, radius=11, fill="#38bdf8", outline="white")

    def draw_shield_badge(self, cx, cy, radius=14, fill="#38bdf8", outline="#e0f2fe"):
        w = radius * 0.85
        top_y = cy - radius * 0.90
        mid_y = cy + radius * 0.05
        bot_y = cy + radius * 0.95
        pts = [
            cx - w, top_y,
            cx, top_y - radius * 0.15,
            cx + w, top_y,
            cx + w, mid_y,
            cx, bot_y,
            cx - w, mid_y,
        ]
        self.canvas.create_polygon(pts, fill=fill, outline=outline, width=2, smooth=False)

    def draw_centered_powerup(self, cx, cy, ptype, pinfo):
        r_ring = 20
        self.canvas.create_oval(
            cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring,
            outline=pinfo["color"], width=1, dash=(3, 3)
        )
        if ptype == "SHIELD":
            self.draw_shield_badge(cx, cy, radius=14, fill="#0284c7", outline="#38bdf8")
        else:
            self.canvas.create_text(
                cx, cy,
                text=pinfo["symbol"], font=("Segoe UI Emoji", 19),
                fill=pinfo["color"], anchor="center"
            )

    def get_valid_moves_for_board(self, board, r, c, jumps_only=False):
        """
        Full move control + directional rules:
        - Normal pieces can ONLY move AND capture forward.
        - Kings can move AND capture in all 4 diagonal directions (including backward).
        - Non-mandatory captures: normal moves and capture jumps are both available.
        """
        piece = board[r][c]
        if not piece:
            return {}
        moves = {}

        if piece["king"]:
            dirs = [(-1, -1), (-1, 1), (1, -1), (1, 1)]
        else:
            dirs = [(-1, -1), (-1, 1)] if piece["color"] == "RED" else [(1, -1), (1, 1)]

        # Capture jumps (restricted to allowed directions: forward-only until King)
        for dr, dc in dirs:
            mr, mc = r + dr, c + dc
            jr, jc = r + 2 * dr, c + 2 * dc
            if 0 <= jr < BOARD_SIZE and 0 <= jc < BOARD_SIZE:
                mid = board[mr][mc]
                if mid and mid["color"] != piece["color"] and board[jr][jc] is None:
                    moves[(jr, jc)] = (mr, mc)

        if jumps_only:
            return moves

        # Standard diagonal moves (always included alongside captures)
        for dr, dc in dirs:
            nr, nc = r + dr, c + dc
            if 0 <= nr < BOARD_SIZE and 0 <= nc < BOARD_SIZE and board[nr][nc] is None:
                moves[(nr, nc)] = None
        return moves

    def get_valid_moves(self, r, c, jumps_only=False):
        return self.get_valid_moves_for_board(self.board, r, c, jumps_only)

    def end_chain_turn(self):
        """Allow the player to stop a multi-jump chain whenever they choose."""
        if self.game_over or self.turn != self.my_color or not self.chain_piece:
            return
        self.sfx.play("select")
        self.chain_piece = None
        self.selected = None
        self.valid_moves = {}
        self.turn = "BLUE" if self.turn == "RED" else "RED"
        event_msg = f"{self.my_color} ended multi-jump chain."
        self.draw_board()
        self.update_status(event_msg)

        if self.mode in ("LAN", "ONLINE"):
            self.send_data({
                "type": "SYNC",
                "board": self.board,
                "tiles": {f"{r},{c}": k for (r, c), k in self.tiles.items()},
                "turn": self.turn,
                "chain_piece": None,
                "event": event_msg,
                "sfx": "select"
            })

        self.schedule_ai_turn()

    def on_board_click(self, event):
        if self.game_over or self.turn != self.my_color:
            return

        dc = event.x // TILE_SIZE
        dr = event.y // TILE_SIZE
        r = dr if self.my_color == "RED" else (BOARD_SIZE - 1 - dr)
        c = dc if self.my_color == "RED" else (BOARD_SIZE - 1 - dc)

        if not (0 <= r < BOARD_SIZE and 0 <= c < BOARD_SIZE):
            return

        if (r, c) in self.valid_moves:
            self.execute_move(self.selected, (r, c), self.valid_moves[(r, c)])
            return

        # Clicking the active multi-jump piece again ends the chain early
        if self.chain_piece:
            if (r, c) == self.chain_piece:
                self.end_chain_turn()
            return

        piece = self.board[r][c]
        if piece and piece["color"] == self.my_color:
            self.sfx.play("select")
            self.selected = (r, c)
            self.valid_moves = self.get_valid_moves(r, c)
            self.draw_board()

    def execute_move(self, start, end, captured):
        sr, sc = start
        er, ec = end
        active_color = self.turn
        piece = self.board[sr][sc]
        self.board[sr][sc] = None
        self.board[er][ec] = piece

        event_msg = f"{active_color} moved to ({er}, {ec})."
        sfx_to_play = "move"
        was_capture = False
        shield_blocked = False

        if captured:
            cr, cc = captured
            target = self.board[cr][cc]
            if target["shield"]:
                target["shield"] = False
                self.board[er][ec] = None
                self.board[sr][sc] = piece
                er, ec = sr, sc
                shield_blocked = True
                sfx_to_play = "shield_block"
                event_msg = f"🛡️ {target['color']}'s Shield blocked the capture!"
            else:
                self.board[cr][cc] = None
                was_capture = True
                sfx_to_play = "capture"
                event_msg = f"⚔️ {active_color} captured a piece!"

        if (piece["color"] == "RED" and er == 0) or (piece["color"] == "BLUE" and er == BOARD_SIZE - 1):
            if not piece["king"]:
                piece["king"] = True
                sfx_to_play = "king"
                event_msg += " 👑 Crowned King!"

        extra_turn = False
        teleported = False

        if (er, ec) in self.tiles:
            ptype = self.tiles.pop((er, ec))
            if ptype == "BOOST":
                extra_turn = True
                sfx_to_play = "powerup"
                event_msg = "⚡ BOOST! Bonus turn granted!"
            elif ptype == "SHIELD":
                piece["shield"] = True
                sfx_to_play = "powerup"
                event_msg = "🛡️ SHIELD! Piece is now protected!"
            elif ptype == "PORTAL":
                open_cells = [
                    (r, c) for r in range(BOARD_SIZE) for c in range(BOARD_SIZE)
                    if (r + c) % 2 == 1 and self.board[r][c] is None
                ]
                if open_cells:
                    nr, nc = random.choice(open_cells)
                    self.board[er][ec] = None
                    self.board[nr][nc] = piece
                    er, ec = nr, nc
                    teleported = True
                    sfx_to_play = "powerup"
                    event_msg = f"🌀 PORTAL! Teleported to ({nr}, {nc})!"
            elif ptype == "BOMB":
                blasted = 0
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        br, bc = er + dr, ec + dc
                        if 0 <= br < BOARD_SIZE and 0 <= bc < BOARD_SIZE:
                            adj = self.board[br][bc]
                            if adj and adj["color"] != active_color:
                                if adj["shield"]:
                                    adj["shield"] = False
                                else:
                                    self.board[br][bc] = None
                                    blasted += 1
                sfx_to_play = "bomb"
                event_msg = f"💥 BOMB! Eliminated {blasted} adjacent enemy piece(s)!"

        if len(self.tiles) < 3:
            self.spawn_powerups(2)

        next_jumps = {}
        if was_capture and not shield_blocked and not teleported:
            next_jumps = self.get_valid_moves(er, ec, jumps_only=True)

        if next_jumps:
            self.chain_piece = (er, ec)
            self.selected = (er, ec)
            self.valid_moves = next_jumps
            event_msg += " 🔥 Multi-jump available (or end turn)."
        else:
            self.chain_piece = None
            self.selected = None
            self.valid_moves = {}
            if not extra_turn:
                self.turn = "BLUE" if self.turn == "RED" else "RED"

        self.sfx.play(sfx_to_play)
        self.draw_board()
        self.update_status(event_msg)

        if self.mode in ("LAN", "ONLINE"):
            self.send_data({
                "type": "SYNC",
                "board": self.board,
                "tiles": {f"{r},{c}": k for (r, c), k in self.tiles.items()},
                "turn": self.turn,
                "chain_piece": list(self.chain_piece) if self.chain_piece else None,
                "event": event_msg,
                "sfx": sfx_to_play
            })

        if self.check_winner():
            return

        self.schedule_ai_turn()

    # ---------------- 4-TIER AI ENGINE ----------------
    def get_all_moves_for_color(self, board, color, chain_piece=None):
        if chain_piece:
            r, c = chain_piece
            jumps = self.get_valid_moves_for_board(board, r, c, jumps_only=True)
            return [((r, c), dest, cap) for dest, cap in jumps.items()]

        all_moves = []
        for r in range(BOARD_SIZE):
            for c in range(BOARD_SIZE):
                p = board[r][c]
                if p and p["color"] == color:
                    vm = self.get_valid_moves_for_board(board, r, c)
                    for dest, cap in vm.items():
                        all_moves.append(((r, c), dest, cap))
        return all_moves

    def simulate_step(self, board, tiles, start, end, cap, color):
        b = copy.deepcopy(board)
        t = dict(tiles)
        sr, sc = start
        er, ec = end
        piece = b[sr][sc]
        b[sr][sc] = None
        b[er][ec] = piece

        was_capture = False
        shield_blocked = False
        teleported = False

        if cap:
            cr, cc = cap
            target = b[cr][cc]
            if target and target["shield"]:
                target["shield"] = False
                b[er][ec] = None
                b[sr][sc] = piece
                er, ec = sr, sc
                shield_blocked = True
            else:
                b[cr][cc] = None
                was_capture = True

        if (piece["color"] == "RED" and er == 0) or (piece["color"] == "BLUE" and er == BOARD_SIZE - 1):
            piece["king"] = True

        extra_turn = False
        if (er, ec) in t:
            ptype = t.pop((er, ec))
            if ptype == "BOOST":
                extra_turn = True
            elif ptype == "SHIELD":
                piece["shield"] = True
            elif ptype == "PORTAL":
                teleported = True
            elif ptype == "BOMB":
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        br, bc = er + dr, ec + dc
                        if 0 <= br < BOARD_SIZE and 0 <= bc < BOARD_SIZE:
                            adj = b[br][bc]
                            if adj and adj["color"] != color:
                                if adj["shield"]:
                                    adj["shield"] = False
                                else:
                                    b[br][bc] = None

        next_chain = None
        if was_capture and not shield_blocked and not teleported:
            jumps = self.get_valid_moves_for_board(b, er, ec, jumps_only=True)
            if jumps:
                next_chain = (er, ec)

        if next_chain or extra_turn:
            next_turn = color
        else:
            next_turn = "RED" if color == "BLUE" else "BLUE"

        return b, t, next_turn, next_chain

    def evaluate_board(self, board, tiles):
        score = 0.0
        for r in range(BOARD_SIZE):
            for c in range(BOARD_SIZE):
                p = board[r][c]
                if not p:
                    continue
                val = 100.0
                if p["king"]:
                    val += 65.0
                else:
                    adv = r if p["color"] == "BLUE" else (BOARD_SIZE - 1 - r)
                    val += adv * 4.5
                if p["shield"]:
                    val += 35.0
                if 2 <= c <= 5 and 2 <= r <= 5:
                    val += 6.0
                if (p["color"] == "BLUE" and r == 0) or (p["color"] == "RED" and r == BOARD_SIZE - 1):
                    val += 8.0

                if p["color"] == self.ai_color:
                    score += val
                else:
                    score -= val
        return score

    def minimax(self, board, tiles, depth, alpha, beta, turn_color, chain_piece):
        moves = self.get_all_moves_for_color(board, turn_color, chain_piece)
        if depth == 0 or not moves:
            if not moves:
                return (-9999 if turn_color == self.ai_color else 9999), None
            return self.evaluate_board(board, tiles), None

        maximizing = (turn_color == self.ai_color)
        best_move = moves[0]

        if maximizing:
            max_eval = -float("inf")
            for mv in moves:
                nb, nt, nturn, nchain = self.simulate_step(board, tiles, mv[0], mv[1], mv[2], turn_color)
                next_depth = depth if nchain else depth - 1
                ev, _ = self.minimax(nb, nt, next_depth, alpha, beta, nturn, nchain)
                if ev > max_eval:
                    max_eval = ev
                    best_move = mv
                alpha = max(alpha, ev)
                if beta <= alpha:
                    break
            return max_eval, best_move
        else:
            min_eval = float("inf")
            for mv in moves:
                nb, nt, nturn, nchain = self.simulate_step(board, tiles, mv[0], mv[1], mv[2], turn_color)
                next_depth = depth if nchain else depth - 1
                ev, _ = self.minimax(nb, nt, next_depth, alpha, beta, nturn, nchain)
                if ev < min_eval:
                    min_eval = ev
                    best_move = mv
                beta = min(beta, ev)
                if beta <= alpha:
                    break
            return min_eval, best_move

    def ai_take_turn(self):
        if self.mode != "AI" or self.game_over or self.turn != self.ai_color:
            return

        moves = self.get_all_moves_for_color(self.board, self.ai_color, self.chain_piece)
        if not moves:
            self.game_over = True
            self.sfx.play("win")
            self.record_game_result("win")
            self.update_status("AI has no moves left! YOU WIN!")
            messagebox.showinfo("Victory", "AI has no moves left! YOU WIN!")
            return

        cfg = DIFFICULTY_CONFIG[self.ai_difficulty]
        if random.random() < cfg["randomness"]:
            chosen = random.choice(moves)
        else:
            _, chosen = self.minimax(
                self.board, self.tiles, cfg["depth"],
                -float("inf"), float("inf"), self.ai_color, self.chain_piece
            )
            if not chosen:
                chosen = random.choice(moves)

        self.execute_move(chosen[0], chosen[1], chosen[2])

    def check_winner(self):
        red_count = sum(1 for r in self.board for p in r if p and p["color"] == "RED")
        blue_count = sum(1 for r in self.board for p in r if p and p["color"] == "BLUE")
        if red_count == 0:
            self.game_over = True
            if self.mode == "AI":
                winner = "YOU (BLUE)" if self.my_color == "BLUE" else f"AI ({self.ai_difficulty})"
            else:
                winner = "BLUE"
            self.sfx.play("lose" if self.my_color == "RED" else "win")
            self.record_game_result("loss" if self.my_color == "RED" else "win")
            self.update_status(f"{winner} WINS THE MATCH!")
            messagebox.showinfo("Game Over", f"{winner} WINS THE MATCH!")
            return True
        elif blue_count == 0:
            self.game_over = True
            if self.mode == "AI":
                winner = "YOU (RED)" if self.my_color == "RED" else f"AI ({self.ai_difficulty})"
            else:
                winner = "RED"
            self.sfx.play("win" if self.my_color == "RED" else "lose")
            self.record_game_result("win" if self.my_color == "RED" else "loss")
            self.update_status(f"{winner} WINS THE MATCH!")
            messagebox.showinfo("Game Over", f"{winner} WINS THE MATCH!")
            return True
        return False

    def record_game_result(self, outcome):
        if self.result_recorded:
            return
        self.result_recorded = True
        self.profile.record_result(outcome)


def main():
    root = tk.Tk()
    app = ModernCheckersLAN(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        input("\nAn unexpected error occurred. Press Enter to close...")
