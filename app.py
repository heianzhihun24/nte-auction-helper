# app.py - 完整版（新增已知件数支持）
import atexit
import datetime
import math
import os
import random
import re
import sys
import multiprocessing
import tempfile
import time
import threading
from functools import lru_cache
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError
import json
from flask import Flask, render_template, request, jsonify, send_file, abort

try:
    from PIL import Image
    from PIL import ImageGrab
except ImportError:
    Image = None
    ImageGrab = None

try:
    import win32gui
except ImportError:
    win32gui = None

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    RapidOCR = None

if getattr(sys, "frozen", False):
    RESOURCE_DIR = sys._MEIPASS
    DATA_DIR = os.path.dirname(sys.executable)
else:
    RESOURCE_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = RESOURCE_DIR

app = Flask(
    __name__,
    template_folder=os.path.join(RESOURCE_DIR, "templates"),
    static_folder=os.path.join(RESOURCE_DIR, "static"),
)

APP_ICON_CANDIDATES = [
    r"C:\Users\armstrong\AppData\Local\Temp\codex-clipboard-f7ce13d5-3c99-481c-9c5e-128ff7ff3695.png",
    r"C:\Users\ARMSTR~1\AppData\Local\Temp\codex-clipboard-f7ce13d5-3c99-481c-9c5e-128ff7ff3695.png",
    r"C:\Users\armstrong\AppData\Local\Temp\codex-clipboard-bb06e5ac-fd80-49cc-8b1b-0b87ddbc1df2.png",
    r"C:\Users\ARMSTR~1\AppData\Local\Temp\codex-clipboard-bb06e5ac-fd80-49cc-8b1b-0b87ddbc1df2.png",
]

DECORATIVE_BADGE_CANDIDATES = [
    r"C:\Users\armstrong\AppData\Local\Temp\codex-clipboard-c20980cc-fbe8-4576-ade2-8d8452a79da0.png",
    r"C:\Users\ARMSTR~1\AppData\Local\Temp\codex-clipboard-c20980cc-fbe8-4576-ade2-8d8452a79da0.png",
    r"C:\Users\armstrong\AppData\Local\Temp\codex-clipboard-0fe5517b-806b-4d41-8ec9-07069353ed61.png",
    r"C:\Users\ARMSTR~1\AppData\Local\Temp\codex-clipboard-0fe5517b-806b-4d41-8ec9-07069353ed61.png",
]

BANNER_CANDIDATES = [
    r"C:\Users\armstrong\AppData\Local\Temp\codex-clipboard-35e0a06f-8e30-44d2-9ef4-afd7a40c4e21.png",
    r"C:\Users\ARMSTR~1\AppData\Local\Temp\codex-clipboard-35e0a06f-8e30-44d2-9ef4-afd7a40c4e21.png",
]


def _first_existing_path(candidates):
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return candidate
    return None


storage_lock = threading.RLock()
history_undo_lock = threading.RLock()
MAX_SEARCH_TIMEOUT = 60.0
MAX_OCR_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PRICE_LIST_ITEMS = 100
AUTO_FROM_ANALYSIS_DEDUP_LIMIT = 5
AUTO_FROM_ANALYSIS_DEDUP_WINDOW_MINUTES = 10
MAX_CACHE_SIZE = 100
LAST_HISTORY_SNAPSHOT = None


def _safe_int(value, default=None, min_value=None, max_value=None):
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    if min_value is not None and parsed < min_value:
        return default
    if max_value is not None and parsed > max_value:
        return default
    return parsed


def _parse_int_list(values, *, min_value=0, max_items=None):
    if values is None:
        return []
    if isinstance(values, str):
        raw_values = [item.strip() for item in values.split(",") if item.strip()]
    else:
        raw_values = list(values)

    parsed = []
    for raw in raw_values:
        number = _safe_int(raw, default=None, min_value=min_value)
        if number is None:
            raise ValueError(f"无效价格: {raw}")
        parsed.append(number)
        if max_items is not None and len(parsed) >= max_items:
            break
    return parsed


def _parse_red_prices(values):
    known_prices = []
    unknown_count = 0
    if values is None:
        return known_prices, unknown_count

    if isinstance(values, str):
        raw_values = [item.strip() for item in values.split(",") if item.strip()]
    else:
        raw_values = list(values)

    for raw in raw_values:
        token = str(raw).strip()
        if not token:
            continue
        if token.lower() in {"unknown", "-1", "none", "null"}:
            unknown_count += 1
            continue
        number = _safe_int(token, default=None, min_value=0)
        if number is None:
            raise ValueError(f"无效价格: {raw}")
        known_prices.append(number)

    return known_prices, unknown_count


def _read_json_file(path, default):
    with storage_lock:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default


def _write_json_file(path, payload, *, ensure_ascii=False, backup=False):
    directory = os.path.dirname(path) or DATA_DIR
    os.makedirs(directory, exist_ok=True)
    with storage_lock:
        if backup and os.path.exists(path):
            backup_file = path + ".bak"
            try:
                with open(path, "r", encoding="utf-8") as source:
                    old_data = source.read()
                with open(backup_file, "w", encoding="utf-8") as target:
                    target.write(old_data)
            except OSError:
                pass

        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=ensure_ascii)
                f.flush()
                os.fsync(f.fileno())
            return True
        except Exception as exc:
            print(f"[ERROR] 写入失败: {path}, 原因: {exc}")
            return False


def _trim_cache(cache, max_size=MAX_CACHE_SIZE):
    if not isinstance(cache, dict):
        return
    while len(cache) > max_size:
        cache.pop(next(iter(cache)))

# ========================== USER CONFIG ==========================
PRICES = [
    4975, 5041, 5047, 5555, 7500, 7547, 7610, 7648, 9040, 9938,
    11974, 11981, 12116, 12164, 13632, 15024, 15037, 15108, 15309,
    18031, 18193, 18288, 19926, 20238, 21012, 22297, 22336, 22770,
    22847, 27159, 27246, 30211, 30264, 37558, 38316, 51077, 60040,
    60285, 62456, 76591, 77777, 80754, 88888, 101403, 101537, 101554,
    111111, 124816, 202798, 271827
]

GOLD_SIZES = [
    1, 1, 1, 1, 2, 2, 2, 1, 1, 1,
    3, 4, 3, 3, 2, 3, 4, 4, 4, 4,
    3, 5, 4, 3, 3, 6, 6, 6, 6, 9,
    5, 6, 9, 2, 2, 25, 2, 2, 4, 6,
    3, 4, 6, 4, 12, 16, 4, 12, 20, 20
]

GOLD_DIMENSIONS = [
    (1, 1), (1, 1), (1, 1), (1, 1), (1, 2), (2, 1), (2, 1), (1, 1), (1, 1), (1, 1),
    (3, 1), (2, 2), (1, 3), (3, 1), (1, 2), (1, 3), (2, 2), (2, 2), (1, 4), (2, 2),
    (3, 1), (1, 5), (2, 2), (3, 1), (1, 3), (2, 3), (2, 3), (2, 3), (2, 3), (3, 3),
    (1, 5), (2, 3), (3, 3), (2, 1), (1, 2), (5, 5), (1, 2), (2, 1), (1, 4), (2, 3),
    (1, 3), (2, 2), (2, 3), (4, 1), (4, 3), (4, 4), (4, 1), (4, 3), (4, 5), (4, 5)
]

GOLD_NAMES = [
    "落日珍珠", "光之方", "第23页", "海星", "『方盒科技』智能手表", "缄默花瓣", "大满贯手握", "桂冠",
    "猫丸秘制豚骨拉面", "绯红宝石", "自由数据线", "『方盒科技』充电宝", "『方盒科技』电容笔", "骑士车贴",
    "黄釉雅器", "气象指南", "盈雪点翠", "蓝焰火花塞", "生春鞘", "万能适配器", "名为尊贵的冠冕", "『截云』",
    "凝华海露", "缠枝花纹筷", "万花筒", "心猎铁骑L3-以一当千", "絮语之种", "心猎铁骑L2-闪焰冲锋",
    "心猎铁骑L1-必杀一击", "轮椅模型", "『墙身好伙伴！』", "海盐心迷宫", "浅绯祈手办", "巡哨-干练精英",
    "灿金环", "万有星仪", "算力面包", "澄空之眼", "青花花瓶", "映像机", "名为显赫的权杖", "双颈玉瓶-白",
    "片刻驻足", "琉璃尾", "条纹椰", "赤色来电", "金龙鱼", "罐装随心泥", "大饼", "乔望尼金雕像"
]

ERROR_MARGIN = 1.0
MAX_SEARCH_SIZE = 7
MAX_LIST_SIZE = 14
NUM_WORKERS = max(1, min(os.cpu_count() or 7, 20))
MAX_REPEAT = 2
MAX_COMBOS_PER_N = 500
DISPLAY_COMBOS = 10
UNKNOWN_RED_QUANTILES = (62000, 102000, 289000)
RED_BLEND_WEIGHT = 0.5
MIN_RED_SAMPLES = 10
RED_EXACT_LIMIT = 6
# =================================================================

# ========================== RED ITEM CONFIG ==========================
RED_PRICES_ALL = [
    29977, 31618, 50000, 52000, 59440, 61740, 61803, 76008, 78800,
    80608, 81088, 88600, 100000, 101860, 150051, 200201, 239342,
    240208, 260423, 280000, 288888, 300000, 366112, 500001, 577777,
    1314520, 5121024, 11235813, 20171210, 22668888
]

RED_SIZES = [
    2, 4, 1, 16, 16, 1, 1, 2, 2, 6,
    8, 4, 9, 3, 2, 4, 6, 9, 9, 2,
    5, 4, 6, 25, 6, 1, 2, 4, 25, 16
]

RED_DIMENSIONS_ALL = [
    (2, 1), (2, 2), (1, 1), (4, 4), (4, 4), (1, 1), (1, 1), (2, 1), (2, 1), (2, 3),
    (2, 4), (2, 2), (3, 3), (1, 3), (1, 2), (2, 2), (3, 2), (3, 3), (3, 3), (1, 2),
    (5, 1), (1, 4), (3, 2), (5, 5), (3, 2), (1, 1), (2, 1), (2, 2), (5, 5), (5, 5)
]

RED_NAMES_ALL = [
    "酥酥酥天丼", "『摇星』", "『泪滴』", "鲸歌", "K01模型", "混沌谜核", "『几何』摆件", "图特U盘",
    "鸣佩", "霜铁交响", "莹碧翡翠", "崭新限量排球", "吨吨锤", "细颈连纹瓶", "他山之石", "永生花环",
    "便携式折叠屏", "九格小食", "一簇幽火", "酷辣辣辣条", "曜目权柄", "白龙王", "未知门禁卡", "储钱小哼",
    "古旧手提箱", "『永恒之心』", "超级存储盘", "碧波天垂", "pendragon模型", "金锦鲤雕像"
]

RED_PRICES = [p for p in RED_PRICES_ALL if p <= 1000000]
RED_DIMENSIONS = RED_DIMENSIONS_ALL[:len(RED_PRICES)]
RED_NAMES = RED_NAMES_ALL[:len(RED_PRICES)]

# 红色权重：以14万为基础价调整
DEFAULT_RED_WEIGHTS = [
    # 3-8万: 权重5.0
    5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0,
    # 8-10万: 权重4.0
    4.0, 4.0, 4.0, 4.0,
    # 15-20万: 权重3.0
    3.0, 3.0,
    # 20-30万: 权重2.5
    2.5, 2.5, 2.5, 2.5, 2.5, 2.5,
    # 30-58万: 权重2.0
    2.0, 2.0, 2.0,
]

RED_SIZES_FILTERED = RED_SIZES[:len(RED_PRICES)]
PRICES_SET = set(PRICES)
PRICE_TO_SIZE = dict(zip(PRICES, GOLD_SIZES))

def match_dimensions(width, height, dimensions_list, prices_list):
    """根据划选区域的长宽，返回所有严格匹配的候选价格"""
    matches = []
    for price, dim in zip(prices_list, dimensions_list):
        if not dim or len(dim) < 2:
            continue
        if dim[0] == width and dim[1] == height:
            matches.append(price)
    return matches


def _parse_region_specs(raw_regions):
    regions = []
    for item in raw_regions or []:
        if not isinstance(item, dict):
            continue
        width = _safe_int(item.get("width"), default=None, min_value=1, max_value=10)
        height = _safe_int(item.get("height"), default=None, min_value=1, max_value=25)
        if width is None or height is None:
            continue
        regions.append((width, height))
    return regions


def _region_candidate_sets(regions, dimensions_list, prices_list):
    candidate_sets = []
    for width, height in regions or []:
        matches = match_dimensions(width, height, dimensions_list, prices_list)
        if matches:
            candidate_sets.append(tuple(sorted(set(matches))))
    return candidate_sets


BASE_DIR = RESOURCE_DIR
WEIGHTS_FILE = os.path.join(DATA_DIR, "red_weights.json")
HISTORY_FILE = os.path.join(DATA_DIR, "red_history.json")
LEGACY_HISTORY_FILE = HISTORY_FILE
MEMORY_DIR = DATA_DIR
MEMORY_CONFIG_FILE = os.path.join(MEMORY_DIR, "memory_config.json")
CUSTOM_BIDS_FILE = os.path.join(DATA_DIR, "custom_bids.json")
HISTORY_DEFAULT_GROUP = "v1.3"
HISTORY_SCHEMA_VERSION = 2
DATABASE_DIR = os.path.join(BASE_DIR, "database")


def _quality_item_payload(quality):
    if quality == "gold":
        return {
            "prices": PRICES,
            "names": GOLD_NAMES,
            "dimensions": GOLD_DIMENSIONS,
            "sizes": GOLD_SIZES,
            "folder": os.path.join(DATABASE_DIR, "gold_items"),
        }
    if quality == "red":
        return {
            "prices": RED_PRICES_ALL,
            "names": RED_NAMES_ALL,
            "dimensions": RED_DIMENSIONS_ALL,
            "sizes": RED_SIZES,
            "folder": os.path.join(DATABASE_DIR, "red_items"),
        }
    return None

def load_red_weights():
    data = _read_json_file(WEIGHTS_FILE, {})
    if isinstance(data, dict):
        weights = data.get("weights", DEFAULT_RED_WEIGHTS)
        if len(weights) >= len(RED_PRICES):
            return weights[:len(RED_PRICES)]
    default_weights = DEFAULT_RED_WEIGHTS.copy()
    _write_json_file(WEIGHTS_FILE, {"weights": default_weights}, ensure_ascii=False, backup=False)
    return default_weights

def save_red_weights(weights):
    _write_json_file(WEIGHTS_FILE, {"weights": weights})

RED_WEIGHTS = load_red_weights()

def load_history():
    data = _read_json_file(HISTORY_FILE, {"auctions": []})
    normalized = normalize_history_data(data)
    if normalized != data:
        _write_json_file(HISTORY_FILE, normalized, ensure_ascii=False, backup=True)
    return normalized

def save_history(history):
    normalized = normalize_history_data(history)
    print(f"[DEBUG] save_history 写入: {HISTORY_FILE}")
    success = _write_json_file(HISTORY_FILE, normalized, ensure_ascii=False, backup=True)
    if not success:
        raise RuntimeError("记忆池保存失败")
    return normalized

def _normalize_custom_bid_values(values):
    normalized = []
    if not isinstance(values, list):
        return normalized
    for value in values:
        parsed = _safe_int(value, default=None, min_value=1)
        if parsed is None:
            continue
        normalized.append(str(parsed))
    return list(dict.fromkeys(normalized))


def load_custom_bids():
    data = _read_json_file(CUSTOM_BIDS_FILE, {"values": []})
    raw_values = data.get("values", []) if isinstance(data, dict) else []
    normalized = _normalize_custom_bid_values(raw_values)
    if not os.path.exists(CUSTOM_BIDS_FILE):
        payload = {
            "schema_version": 1,
            "values": normalized,
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _write_json_file(CUSTOM_BIDS_FILE, payload, ensure_ascii=False, backup=False)
    return normalized


def save_custom_bids(values):
    normalized = _normalize_custom_bid_values(values)
    payload = {
        "schema_version": 1,
        "values": normalized,
        "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    _write_json_file(CUSTOM_BIDS_FILE, payload, ensure_ascii=False, backup=True)
    return normalized


def _safe_float(value, default=None, min_value=None, max_value=None):
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if min_value is not None and parsed < min_value:
        return default
    if max_value is not None and parsed > max_value:
        return default
    return parsed


def _today_string():
    return datetime.datetime.now().strftime("%Y-%m-%d")


def _parse_history_timestamp(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _normalize_price_weights(values, prices):
    if isinstance(values, dict):
        weights = [0.0] * len(prices)
        for idx, price in enumerate(prices):
            weights[idx] = _safe_float(values.get(str(price), values.get(price, 0.0)), default=0.0, min_value=0.0) or 0.0
        return weights
    if isinstance(values, list) and len(values) >= len(prices):
        parsed = []
        for item in values[:len(prices)]:
            parsed.append(_safe_float(item, default=0.0, min_value=0.0) or 0.0)
        return parsed
    return None


def _default_history_group(name=HISTORY_DEFAULT_GROUP):
    return {
        "created": _today_string(),
        "auctions": [],
        "weight": 1.0,
        "price_weights": None,
    }


def _normalize_auction_item(auction):
    if not isinstance(auction, dict):
        return None
    try:
        prices = _parse_int_list(auction.get("prices", []), min_value=0, max_items=MAX_PRICE_LIST_ITEMS)
    except ValueError:
        return None
    if not prices:
        return None
    item = {
        "prices": prices,
        "time": str(auction.get("time") or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    }
    source = auction.get("source")
    if source:
        item["source"] = source
    return item


def _normalize_group_payload(name, payload):
    if not isinstance(payload, dict):
        payload = {}
    group = _default_history_group(name)
    group["created"] = str(payload.get("created") or group["created"])
    group["weight"] = _safe_float(payload.get("weight", 1.0), default=1.0, min_value=0.0, max_value=10.0) or 0.0
    auctions = []
    for auction in payload.get("auctions", []) or []:
        normalized = _normalize_auction_item(auction)
        if normalized:
            auctions.append(normalized)
    group["auctions"] = auctions
    price_weights = _normalize_price_weights(payload.get("price_weights"), RED_PRICES)
    if price_weights is not None:
        group["price_weights"] = price_weights
    else:
        group["price_weights"] = None
    return group


def normalize_history_data(data):
    if not isinstance(data, dict):
        data = {}

    if "groups" not in data:
        auctions = []
        for auction in data.get("auctions", []) or []:
            normalized = _normalize_auction_item(auction)
            if normalized:
                auctions.append(normalized)
        groups = {
            HISTORY_DEFAULT_GROUP: {
                "created": _today_string(),
                "auctions": auctions,
                "weight": 1.0,
                "price_weights": None,
            }
        }
        return {
            "schema_version": HISTORY_SCHEMA_VERSION,
            "groups": groups,
            "active_groups": [HISTORY_DEFAULT_GROUP] if auctions or groups else [],
            "current_group": HISTORY_DEFAULT_GROUP,
        }

    groups = {}
    raw_groups = data.get("groups", {})
    if isinstance(raw_groups, dict):
        for name, payload in raw_groups.items():
            group_name = str(name).strip() or HISTORY_DEFAULT_GROUP
            groups[group_name] = _normalize_group_payload(group_name, payload)

    if not groups:
        groups[HISTORY_DEFAULT_GROUP] = _default_history_group(HISTORY_DEFAULT_GROUP)

    active_groups = []
    for group_name in data.get("active_groups", []) or []:
        group_name = str(group_name)
        if group_name in groups and group_name not in active_groups:
            active_groups.append(group_name)

    current_group = str(data.get("current_group") or "").strip()
    if current_group not in groups:
        current_group = active_groups[0] if active_groups else next(iter(groups))

    if not active_groups:
        active_groups = [current_group]

    return {
        "schema_version": HISTORY_SCHEMA_VERSION,
        "groups": groups,
        "active_groups": active_groups,
        "current_group": current_group,
    }


def history_signature(history):
    normalized = normalize_history_data(history)
    groups = normalized.get("groups", {})
    signature_groups = {}
    for name in sorted(groups):
        group = groups.get(name, {})
        auctions = group.get("auctions", []) or []
        counts = Counter()
        for auction in auctions:
            for price in auction.get("prices", []) or []:
                counts[price] += 1
        price_weights = group.get("price_weights")
        if isinstance(price_weights, list):
            price_weights_sig = [round(_safe_float(v, default=0.0, min_value=0.0) or 0.0, 6) for v in price_weights[:len(RED_PRICES)]]
        elif isinstance(price_weights, dict):
            price_weights_sig = {str(k): round(_safe_float(v, default=0.0, min_value=0.0) or 0.0, 6) for k, v in sorted(price_weights.items(), key=lambda item: str(item[0]))}
        else:
            price_weights_sig = None
        signature_groups[name] = {
            "created": str(group.get("created") or ""),
            "weight": round(_safe_float(group.get("weight", 1.0), default=1.0, min_value=0.0, max_value=10.0) or 0.0, 6),
            "auction_count": len(auctions),
            "price_counts": sorted((int(price), int(count)) for price, count in counts.items()),
            "price_weights": price_weights_sig,
        }
    payload = {
        "schema_version": normalized.get("schema_version", HISTORY_SCHEMA_VERSION),
        "current_group": normalized.get("current_group"),
        "active_groups": list(normalized.get("active_groups", [])),
        "groups": signature_groups,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _snapshot_history(history):
    return json.loads(json.dumps(normalize_history_data(history), ensure_ascii=False))


def _store_history_snapshot(history, action, target=None):
    global LAST_HISTORY_SNAPSHOT
    snapshot = {
        "history": _snapshot_history(history),
        "action": str(action or ""),
        "target": target,
        "created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    with history_undo_lock:
        LAST_HISTORY_SNAPSHOT = snapshot
    return snapshot


def _pop_history_snapshot():
    global LAST_HISTORY_SNAPSHOT
    with history_undo_lock:
        snapshot = LAST_HISTORY_SNAPSHOT
        LAST_HISTORY_SNAPSHOT = None
    return snapshot


def _normalize_group_name(name, fallback=HISTORY_DEFAULT_GROUP):
    group_name = str(name or "").strip()
    return group_name or fallback


def _history_groups(history):
    if not isinstance(history, dict):
        return {}
    groups = history.get("groups", {})
    return groups if isinstance(groups, dict) else {}


def _get_current_group_name(history):
    groups = _history_groups(history)
    if not groups:
        return HISTORY_DEFAULT_GROUP
    current_group = _normalize_group_name(history.get("current_group"), "")
    if current_group in groups:
        return current_group
    active_groups = _get_active_group_names(history)
    if active_groups:
        return active_groups[0]
    return next(iter(groups))


def _set_current_group(history, group_name):
    history["current_group"] = _normalize_group_name(group_name)
    return history["current_group"]


def _group_auction_count(group):
    return len(group.get("auctions", []) or [])


def _group_price_counts(group, prices=None):
    prices = prices if prices is not None else RED_PRICES
    counts = Counter()
    for auction in group.get("auctions", []) or []:
        for price in auction.get("prices", []) or []:
            if price in prices:
                counts[price] += 1
    return counts


def _active_group_weight_map(history, active_groups=None):
    history = normalize_history_data(history)
    groups = history.get("groups", {})
    selected = _get_active_group_names(history, active_groups)
    weight_map = {}
    for group_name in selected:
        group = groups.get(group_name)
        if not group:
            continue
        weight_map[group_name] = _resolve_group_weight(group)
    return weight_map


def _resolve_group_price_weights(group, prices=None):
    prices = prices if prices is not None else RED_PRICES
    return _price_weight_list_to_pmf(group.get("price_weights"), prices) or _price_weight_list_to_pmf(RED_WEIGHTS, prices)


def _append_prices_to_group(history, group_name, prices, *, source=None):
    normalized_history = normalize_history_data(history)
    if isinstance(history, dict):
        history.clear()
        history.update(normalized_history)
        history = history
    else:
        history = normalized_history
    group_name = _normalize_group_name(group_name)
    groups = history.setdefault("groups", {})
    group = groups.setdefault(group_name, _default_history_group(group_name))
    if not prices:
        return False

    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if source == "auto_from_analysis":
        cutoff = datetime.datetime.now() - datetime.timedelta(minutes=AUTO_FROM_ANALYSIS_DEDUP_WINDOW_MINUTES)
        recent_auto_prices = set()
        auto_seen = 0
        for auction in reversed(group.get("auctions", []) or []):
            if auction.get("source") == "auto_from_analysis":
                auto_seen += 1
                auction_time = _parse_history_timestamp(auction.get("time"))
                if auction_time is not None and auction_time < cutoff:
                    break
                recent_auto_prices.update(auction.get("prices", []) or [])
                if auto_seen >= AUTO_FROM_ANALYSIS_DEDUP_LIMIT:
                    break
        new_prices = [p for p in prices if p not in recent_auto_prices]
        if not new_prices:
            return False
        group.setdefault("auctions", []).append({
            "prices": new_prices,
            "time": timestamp,
            "source": source,
        })
        return True

    group.setdefault("auctions", []).append({
        "prices": list(prices),
        "time": timestamp,
        **({"source": source} if source else {}),
    })
    return True


def _rename_history_group(history, old_name, new_name):
    history = normalize_history_data(history)
    old_name = _normalize_group_name(old_name, "")
    new_name = _normalize_group_name(new_name, "")
    if not old_name or not new_name or old_name == new_name:
        return history, old_name
    groups = history.setdefault("groups", {})
    if old_name not in groups:
        raise KeyError(old_name)
    if new_name in groups:
        raise ValueError("记忆组已存在")
    groups[new_name] = groups.pop(old_name)
    if history.get("current_group") == old_name:
        history["current_group"] = new_name
    active_groups = []
    for name in history.get("active_groups", []) or []:
        active_groups.append(new_name if name == old_name else name)
    history["active_groups"] = list(dict.fromkeys(active_groups))
    return history, new_name


def _delete_history_group(history, group_name):
    history = normalize_history_data(history)
    group_name = _normalize_group_name(group_name, "")
    groups = history.setdefault("groups", {})
    if group_name not in groups:
        raise KeyError(group_name)
    removed = groups.pop(group_name)
    active_groups = [name for name in (history.get("active_groups") or []) if name != group_name]
    current_group = history.get("current_group")
    auto_created_default = False
    if current_group == group_name:
        current_group = active_groups[0] if active_groups else (next(iter(groups)) if groups else HISTORY_DEFAULT_GROUP)
    if not groups:
        groups[HISTORY_DEFAULT_GROUP] = _default_history_group(HISTORY_DEFAULT_GROUP)
        current_group = HISTORY_DEFAULT_GROUP
        active_groups = [HISTORY_DEFAULT_GROUP]
        auto_created_default = True
    elif not active_groups:
        active_groups = [current_group if current_group in groups else next(iter(groups))]
    history["active_groups"] = list(dict.fromkeys(active_groups))
    history["current_group"] = current_group if current_group in groups else next(iter(groups))
    return history, removed, auto_created_default


def _group_weight_boosts(group, *, alpha=2.0, min_boost=0.5, max_boost=3.0, prices=None):
    prices = prices if prices is not None else RED_PRICES
    prior_pmf = _resolve_group_price_weights(group, prices)
    if prior_pmf is None:
        prior_pmf = _price_weight_list_to_pmf(RED_WEIGHTS, prices)
    if prior_pmf is None:
        prior_pmf = {price: 1.0 / len(prices) for price in prices} if prices else {}

    counts = _group_price_counts(group, prices)
    total = sum(counts.values())
    price_count = len(prices) or 1
    posterior = {
        price: (float(counts.get(price, 0.0)) + alpha) / (float(total) + alpha * price_count)
        for price in prices
    }
    boosted = []
    for price in prices:
        prior = float(prior_pmf.get(price, 0.0))
        prior = max(prior, 1e-9)
        ratio = posterior[price] / prior
        boost = max(min_boost, min(max_boost, ratio))
        boosted.append(max(1e-9, prior * boost))
    total_boost = sum(boosted)
    if total_boost <= 0:
        return [1.0 / len(prices)] * len(prices) if prices else []
    return [value / total_boost for value in boosted]


def _memory_group_summary(history, group_name):
    groups = _history_groups(history)
    group = groups.get(group_name, {})
    price_counts = _group_price_counts(group, RED_PRICES)
    active_groups = set(_get_active_group_names(history))
    current_group = _get_current_group_name(history)
    return {
        "name": group_name,
        "created": group.get("created"),
        "weight": _resolve_group_weight(group),
        "active": group_name in active_groups,
        "current": group_name == current_group,
        "record_count": _group_auction_count(group),
        "price_counts": dict(sorted(price_counts.items())),
        "auctions": list(group.get("auctions", []) or []),
    }


OCR_ENGINE = None
OCR_ENGINE_LOCK = threading.Lock()


def _parse_ocr_number(raw):
    text = str(raw).strip()
    if not text:
        return None
    text = text.replace("，", ",").replace("．", ".").replace("。", "")
    match = re.search(r"\d[\d,]*(?:\.\d+)?", text)
    if not match:
        return None
    number = match.group(0).replace(",", "")
    if number.endswith("."):
        number = number[:-1]
    try:
        value = float(number)
    except ValueError:
        return None
    if value.is_integer():
        return int(value)
    return value


def _normalize_ocr_text(text):
    return re.sub(r"\s+", "", str(text)).replace("：", ":")


def _extract_number_after_keywords(text, keywords):
    source = _normalize_ocr_text(text)
    for keyword in keywords:
        idx = source.find(keyword)
        if idx == -1:
            continue
        tail = source[idx + len(keyword):]
        tail = tail.lstrip(":=：=为是")
        number = _parse_ocr_number(tail)
        if number is not None:
            return number
        match = re.search(r"\d[\d,]*(?:\.\d+)?", tail)
        if match:
            return _parse_ocr_number(match.group(0))
    return None


def _pick_ocr_line(lines, include_any=(), include_all=(), exclude_any=()):
    best_line = None
    best_score = -1
    for line in lines:
        normalized = _normalize_ocr_text(line)
        if include_all and any(token not in normalized for token in include_all):
            continue
        if include_any and not any(token in normalized for token in include_any):
            continue
        if exclude_any and any(token in normalized for token in exclude_any):
            continue
        score = sum(2 for token in include_all if token in normalized)
        score += sum(1 for token in include_any if token in normalized)
        if score > best_score:
            best_score = score
            best_line = normalized
    return best_line


@lru_cache(maxsize=8192)
def _gold_combo_size_info(combo_prices):
    sizes = tuple(get_gold_size(price) for price in combo_prices)
    return sizes, sum(sizes)


@lru_cache(maxsize=8192)
def _combo_covers_cached(combo_prices, need_items):
    if not need_items:
        return True
    have = Counter(combo_prices)
    return all(have[price] >= count for price, count in need_items)


@lru_cache(maxsize=8192)
def _combo_matches_region_sets_cached(combo_prices, region_candidate_sets):
    if not region_candidate_sets:
        return True
    have = set(combo_prices)
    for candidate_prices in region_candidate_sets:
        if not candidate_prices:
            continue
        if not any(price in have for price in candidate_prices):
            return False
    return True


def _combo_prices_from_cache_entry(combo):
    if isinstance(combo, dict):
        prices = combo.get('prices', [])
        if isinstance(prices, (list, tuple)):
            return [int(p) for p in prices if _safe_int(p, default=None, min_value=0) is not None]
        return []
    if isinstance(combo, (list, tuple)):
        return [int(p) for p in combo if _safe_int(p, default=None, min_value=0) is not None]
    return []


def _strip_combo_details_for_broad_cache(results):
    stripped_results = []
    for result in results or []:
        combos = result.get('combos', [])
        stripped_combos = []
        for combo in combos:
            prices = _combo_prices_from_cache_entry(combo)
            if prices:
                stripped_combos.append(prices)
        stripped_result = dict(result)
        stripped_result['combos'] = stripped_combos
        stripped_results.append(stripped_result)
    return stripped_results


def _extract_ocr_text_items(ocr_result):
    if ocr_result is None:
        return []
    if isinstance(ocr_result, tuple):
        if len(ocr_result) == 2 and isinstance(ocr_result[0], (list, tuple)):
            ocr_result = ocr_result[0]
        elif len(ocr_result) == 1:
            ocr_result = ocr_result[0]
    if not isinstance(ocr_result, (list, tuple)):
        ocr_result = [ocr_result]
    lines = []
    for item in ocr_result:
        text = ""
        score = None
        if isinstance(item, dict):
            text = item.get("text") or item.get("transcription") or ""
            score = item.get("score")
        elif isinstance(item, (list, tuple)):
            if len(item) >= 2 and isinstance(item[1], str):
                text = item[1]
            elif len(item) >= 1 and isinstance(item[0], str):
                text = item[0]
            if len(item) >= 3 and isinstance(item[2], (int, float)):
                score = item[2]
        elif isinstance(item, str):
            text = item
        if text and (score is None or score >= 0.2):
            lines.append(str(text))
    return lines


def _extract_number_from_priority_patterns(text, patterns):
    source = _normalize_ocr_text(text)
    for pattern in patterns:
        match = re.search(pattern, source)
        if not match:
            continue
        for group in match.groups():
            if group is not None:
                number = _parse_ocr_number(group)
                if number is not None:
                    return number
        number = _parse_ocr_number(match.group(0))
        if number is not None:
            return number
    return None


def get_ocr_engine():
    global OCR_ENGINE
    if OCR_ENGINE is not None:
        return OCR_ENGINE
    if RapidOCR is None:
        raise RuntimeError("未安装 rapidocr_onnxruntime，请先安装后再使用屏幕识别")
    with OCR_ENGINE_LOCK:
        if OCR_ENGINE is None:
            OCR_ENGINE = RapidOCR()
    return OCR_ENGINE


def run_rapidocr_on_image_path(image_path):
    engine = get_ocr_engine()
    ocr_result = engine(image_path)
    return _extract_ocr_text_items(ocr_result)


def _extract_ocr_items_with_boxes(ocr_result):
    if ocr_result is None:
        return []
    if isinstance(ocr_result, tuple):
        if len(ocr_result) == 2 and isinstance(ocr_result[0], (list, tuple)):
            ocr_result = ocr_result[0]
        elif len(ocr_result) == 1:
            ocr_result = ocr_result[0]
    if not isinstance(ocr_result, (list, tuple)):
        ocr_result = [ocr_result]

    items = []
    for item in ocr_result:
        box = None
        text = ""
        score = None
        if isinstance(item, dict):
            box = item.get("box") or item.get("points") or item.get("dt_boxes")
            text = item.get("text") or item.get("transcription") or item.get("label") or ""
            score = item.get("score") or item.get("confidence")
        elif isinstance(item, (list, tuple)):
            if len(item) >= 3 and isinstance(item[1], str):
                box = item[0]
                text = item[1]
                score = item[2]
            elif len(item) >= 2 and isinstance(item[0], (list, tuple)) and isinstance(item[1], str):
                box = item[0]
                text = item[1]
            elif len(item) >= 2 and isinstance(item[0], str):
                text = item[0]
                box = item[1]
        if str(text).strip():
            items.append({
                "box": box,
                "text": str(text),
                "score": score,
            })
    return items


def _ocr_box_center(box):
    if not box:
        return None
    points = []
    for point in box:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        x = _safe_float(point[0], default=None)
        y = _safe_float(point[1], default=None)
        if x is None or y is None:
            continue
        points.append((x, y))
    if not points:
        return None
    avg_x = sum(point[0] for point in points) / len(points)
    avg_y = sum(point[1] for point in points) / len(points)
    return avg_x, avg_y


OCR_TEXT_ALIASES = {
    "出价": {"出价", "岀价"},
}


def _capture_screen_ocr_items():
    if ImageGrab is None:
        raise RuntimeError("未安装 Pillow，请先安装后再使用屏幕识别")
    screen = ImageGrab.grab()
    region = {"left": 0, "top": 0, "right": int(screen.size[0]), "bottom": int(screen.size[1])}
    return _capture_region_ocr_items(region)


def _capture_region_ocr_items(region):
    if ImageGrab is None:
        raise RuntimeError("未安装 Pillow，请先安装后再使用屏幕识别")
    if not isinstance(region, dict):
        raise ValueError("无效的截图区域")
    left = _safe_int(region.get("left"), default=None, min_value=0)
    top = _safe_int(region.get("top"), default=None, min_value=0)
    right = _safe_int(region.get("right"), default=None, min_value=0)
    bottom = _safe_int(region.get("bottom"), default=None, min_value=0)
    if None in {left, top, right, bottom}:
        raise ValueError("无效的截图区域")
    if right <= left or bottom <= top:
        raise ValueError("无效的截图区域")

    tmp_path = None
    try:
        image = ImageGrab.grab(bbox=(left, top, right, bottom))
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".png")
        try:
            tmp_path = tmp.name
        finally:
            tmp.close()
        image.save(tmp_path)
        engine = get_ocr_engine()
        ocr_result = engine(tmp_path)
        items = _extract_ocr_items_with_boxes(ocr_result)
        for item in items:
            box = item.get("box")
            if not box:
                continue
            adjusted_box = []
            for point in box:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    continue
                px = _safe_float(point[0], default=None)
                py = _safe_float(point[1], default=None)
                if px is None or py is None:
                    continue
                adjusted_box.append([px + left, py + top])
            if adjusted_box:
                item["box"] = adjusted_box
        return items, (right - left, bottom - top)
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _ocr_target_aliases(candidate):
    normalized = _normalize_ocr_text(candidate)
    aliases = {normalized}
    aliases.update(OCR_TEXT_ALIASES.get(normalized, set()))
    return aliases


def _find_ocr_text_center_in_items(items, candidates, *, min_x=None, max_x=None, min_y=None, max_y=None):
    best_center = None
    best_score = -1.0
    for candidate in candidates or []:
        aliases = _ocr_target_aliases(candidate)
        for item in items or []:
            center = _ocr_box_center(item.get("box"))
            if center is None:
                continue
            x, y = center
            if min_x is not None and x < min_x:
                continue
            if max_x is not None and x > max_x:
                continue
            if min_y is not None and y < min_y:
                continue
            if max_y is not None and y > max_y:
                continue
            text = _normalize_ocr_text(item.get("text"))
            if text not in aliases:
                continue
            score = _safe_float(item.get("score"), default=0.0, min_value=0.0) or 0.0
            if score >= best_score:
                best_center = center
                best_score = score
    return best_center


def _find_ocr_text_center(image_path, candidates):
    try:
        engine = get_ocr_engine()
        ocr_result = engine(image_path)
        items = _extract_ocr_items_with_boxes(ocr_result)
    except Exception:
        return None
    return _find_ocr_text_center_in_items(items, candidates)


def _find_ocr_text_center_in_region(region, candidates):
    try:
        items, _ = _capture_region_ocr_items(region)
        return _find_ocr_text_center_in_items(items, candidates)
    except Exception:
        return None


AUTO_BID_KEYPAD_BOX_RATIO = {
    "left": 0.198,
    "top": 0.484,
    "width": 0.375,
    "height": 0.465,
}
AUTO_BID_CONFIRM_RATIO = (0.704, 0.886)
AUTO_BID_KEYPAD_CELLS = {
    "1": (0, 0),
    "2": (1, 0),
    "3": (2, 0),
    "退格": (3, 0),
    "4": (0, 1),
    "5": (1, 1),
    "6": (2, 1),
    "2x": (3, 1),
    "7": (0, 2),
    "8": (1, 2),
    "9": (2, 2),
    "上轮出价": (3, 2),
    "0": (0, 3),
    "00": (1, 3),
    "0000": (2, 3),
    "清空": (3, 3),
}


def _find_game_window_rect():
    if win32gui is None:
        return None

    matches = []

    def _collector(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = win32gui.GetWindowText(hwnd) or ""
            if "异环" not in title:
                return
            rect = win32gui.GetWindowRect(hwnd)
        except Exception:
            return
        if rect and len(rect) == 4 and rect[2] > rect[0] and rect[3] > rect[1]:
            matches.append(tuple(rect))

    try:
        win32gui.EnumWindows(_collector, None)
    except Exception:
        return None

    if not matches:
        return None
    return max(matches, key=lambda rect: (rect[2] - rect[0]) * (rect[3] - rect[1]))


def _resolve_auto_bid_rect(pyautogui):
    rect = _find_game_window_rect()
    if rect is not None:
        return rect
    screen_width, screen_height = pyautogui.size()
    return (0, 0, int(screen_width), int(screen_height))


def _ratio_point(rect, x_ratio, y_ratio):
    left, top, right, bottom = rect
    width = max(1, right - left)
    height = max(1, bottom - top)
    return (
        int(round(left + width * x_ratio)),
        int(round(top + height * y_ratio)),
    )


def _ratio_region(rect, left_ratio, top_ratio, right_ratio, bottom_ratio):
    left, top, right, bottom = rect
    width = max(1, right - left)
    height = max(1, bottom - top)
    return {
        "left": int(round(left + width * left_ratio)),
        "top": int(round(top + height * top_ratio)),
        "right": int(round(left + width * right_ratio)),
        "bottom": int(round(top + height * bottom_ratio)),
    }


def _auto_bid_keypad_point(rect, label):
    cell = AUTO_BID_KEYPAD_CELLS.get(label)
    if cell is None:
        return None
    left, top, right, bottom = rect
    width = max(1, right - left)
    height = max(1, bottom - top)
    box_left = left + width * AUTO_BID_KEYPAD_BOX_RATIO["left"]
    box_top = top + height * AUTO_BID_KEYPAD_BOX_RATIO["top"]
    box_width = width * AUTO_BID_KEYPAD_BOX_RATIO["width"]
    box_height = height * AUTO_BID_KEYPAD_BOX_RATIO["height"]
    col, row = cell
    cell_width = box_width / 4.0
    cell_height = box_height / 4.0
    return (
        int(round(box_left + cell_width * (col + 0.5))),
        int(round(box_top + cell_height * (row + 0.5))),
    )


def _auto_bid_confirm_point(rect):
    return _ratio_point(rect, AUTO_BID_CONFIRM_RATIO[0], AUTO_BID_CONFIRM_RATIO[1])


def _click_ocr_target(pyautogui, items, candidates, *, min_x=None, max_x=None, min_y=None, max_y=None):
    center = _find_ocr_text_center_in_items(items, candidates, min_x=min_x, max_x=max_x, min_y=min_y, max_y=max_y)
    if center is None:
        return None
    pyautogui.click(int(round(center[0])), int(round(center[1])))
    return center


def extract_abc_fields_from_lines(lines):
    normalized = [_normalize_ocr_text(line) for line in lines if str(line).strip()]
    joined = "".join(normalized)
    sources = normalized + [joined]
    total_line = _pick_ocr_line(
        sources,
        include_all=("总件数",),
        include_any=("紫色", "金色", "红色"),
    )
    purple_line = _pick_ocr_line(
        sources,
        include_all=("紫色", "总数量"),
        exclude_any=("金色",),
    )
    gold_size_line = _pick_ocr_line(
        normalized,
        include_all=("金色", "所占格数"),
        exclude_any=("蓝色", "紫色", "红色", "总件数", "总数量", "平均价值"),
    )
    avg_line = _pick_ocr_line(
        sources,
        include_all=("金色", "平均价值"),
        exclude_any=("紫色",),
    )
    gold_count_line = _pick_ocr_line(
        sources,
        include_all=("金色", "总数量"),
        exclude_any=("蓝色", "紫色", "红色", "所占格", "平均价"),
    )
    total_items = _extract_number_after_keywords(total_line or joined, [
        "本局内紫色金色和红色品质藏品的总件数",
        "本局内所有紫色金色和红色品质藏品的总件数",
        "总件数",
    ])
    purple_count = _extract_number_after_keywords(purple_line or joined, [
        "本局内所有紫色藏品的总数量",
        "本局内所有紫色品质藏品的总数量",
        "所有紫色藏品的总数量",
        "所有紫色品质藏品的总数量",
        "紫色藏品的总数量",
        "紫色品质藏品的总数量",
    ])
    gold_total_size = _extract_number_from_priority_patterns(gold_size_line or "", [
        r"(?:本局内所有|所有|本局内)?金色品质藏品的所占格数(?:为|是|:|：)?\s*(\d[\d,]*)",
        r"(?:本局内所有|所有|本局内)?金色藏品的所占格数(?:为|是|:|：)?\s*(\d[\d,]*)",
        r"金色品质藏品的所占格数(?:为|是|:|：)?\s*(\d[\d,]*)",
        r"金色藏品的所占格数(?:为|是|:|：)?\s*(\d[\d,]*)",
    ]) or _extract_number_after_keywords(gold_size_line or "", [
        "本局内所有金色品质藏品的所占格数",
        "所有金色品质藏品的所占格数",
        "金色品质藏品的所占格数",
        "本局内所有金色藏品的所占格数",
        "所有金色藏品的所占格数",
        "金色藏品的所占格数",
    ])
    avg = _extract_number_after_keywords(avg_line or joined, [
        "本局内所有金色品质藏品的平均价值",
        "所有金色品质藏品的平均价值",
        "金色品质藏品的平均价值",
    ])

    gold_count = _extract_number_from_priority_patterns(gold_count_line or joined, [
        r"(?:本局内所有|所有|本局内)?金色品质藏品的总数量(?:为|是|:|：)?\s*(\d[\d,]*)",
        r"(?:本局内所有|所有|本局内)?金色藏品的总数量(?:为|是|:|：)?\s*(\d[\d,]*)",
        r"金色品质藏品的总数量(?:为|是|:|：)?\s*(\d[\d,]*)",
        r"金色藏品的总数量(?:为|是|:|：)?\s*(\d[\d,]*)",
    ]) or _extract_number_after_keywords(gold_count_line or joined, [
        "本局内所有金色藏品的总数量为",
        "本局内所有金色品质藏品的总数量为",
        "所有金色藏品的总数量为",
        "所有金色品质藏品的总数量为",
        "金色藏品的总数量为",
        "金色品质藏品的总数量为",
        "金色藏品总数量为",
        "金色总数量为",
    ])
    return {
        "total_items": total_items,
        "purple_count": purple_count,
        "gold_count": gold_count,
        "gold_total_size": gold_total_size,
        "avg": avg,
        "raw_lines": lines,
        "joined_text": joined,
    }


# =================================================================

# ========================== 搜索缓存 ==========================
search_cache = {
    'target_avg': None,
    'double_gold': None,
    'total_items': None,
    'purple_count': None,
    'gold_results': None,
    'sizes': [],
    'timestamp': None
}
analysis_result_cache = {}
analysis_broad_cache = {}
cache_lock = threading.Lock()

combo_memo = {}
memo_lock = threading.Lock()
search_prefix_cache = {}
search_executor = None
search_executor_lock = threading.Lock()
search_executor_max_workers = max(1, min(NUM_WORKERS, os.cpu_count() or NUM_WORKERS))
# =================================================================


def get_search_executor():
    global search_executor
    if search_executor is not None:
        return search_executor
    with search_executor_lock:
        if search_executor is None:
            mp_context = multiprocessing.get_context("spawn")
            search_executor = ProcessPoolExecutor(
                max_workers=search_executor_max_workers,
                mp_context=mp_context,
            )
    return search_executor


def _shutdown_search_executor():
    global search_executor
    with search_executor_lock:
        executor = search_executor
        search_executor = None
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=True)


atexit.register(_shutdown_search_executor)


def _complete_gold_sizes(gold_results):
    return [
        size for size in gold_results
        if isinstance(size, int) and not gold_results.get(f'{size}_truncated', False)
    ]


def build_prefix_tables(prices_sorted, max_n, max_repeat):
    m = len(prices_sorted)
    min_table = [[0] * (max_n + 1) for _ in range(m + 1)]
    max_table = [[0] * (max_n + 1) for _ in range(m + 1)]
    for i in range(m - 1, -1, -1):
        for need in range(1, max_n + 1):
            take = min(max_repeat, need)
            min_table[i][need] = take * prices_sorted[i] + min_table[i + 1][need - take]
            max_val = 0
            for k in range(max_repeat + 1):
                if k > need:
                    break
                val = k * prices_sorted[i] + max_table[i + 1][need - k]
                if val > max_val:
                    max_val = val
            max_table[i][need] = max_val
    return min_table, max_table


def get_gold_size(price):
    price = _safe_int(price, default=0, min_value=0) or 0
    original = price if price in PRICES_SET else price // 2
    return PRICE_TO_SIZE.get(original, 0)


def prune_and_search(prices_sorted, n, low, high, max_repeat, min_table, max_table,
                     start_idx=0, start_combo=None, start_sum=0, max_results=None, deadline=None):
    if n <= 0:
        return []
    m = len(prices_sorted)
    if start_idx > m or (start_combo and len(start_combo) > n):
        return []
    remaining_total = n - len(start_combo or [])
    if remaining_total < 0:
        return []
    if start_idx < m:
        if min_table[start_idx][remaining_total] + start_sum > high:
            return []
        if max_table[start_idx][remaining_total] + start_sum < low:
            return []

    results = []
    stop_flag = False
    yield_count = 0

    def backtrack(idx, current_sum, remaining, combo):
        nonlocal stop_flag, yield_count
        yield_count += 1
        if stop_flag:
            return
        if yield_count % 1000 == 0 and deadline and time.perf_counter() > deadline:
            stop_flag = True
            return
        if remaining == 0:
            if low <= current_sum <= high:
                results.append(list(combo))
                if max_results is not None and len(results) >= max_results:
                    stop_flag = True
            return
        if idx >= m:
            return
        if current_sum + min_table[idx][remaining] > high:
            return
        if current_sum + max_table[idx][remaining] < low:
            return
        p = prices_sorted[idx]
        max_take = min(max_repeat, remaining)
        for k in range(max_take + 1):
            if stop_flag:
                break
            nxt_remaining = remaining - k
            nxt_sum = current_sum + k * p
            if nxt_remaining > 0:
                if nxt_sum + min_table[idx + 1][nxt_remaining] > high:
                    continue
                if nxt_sum + max_table[idx + 1][nxt_remaining] < low:
                    continue
            combo.extend([p] * k)
            backtrack(idx + 1, nxt_sum, nxt_remaining, combo)
            for _ in range(k):
                combo.pop()

    combo = list(start_combo) if start_combo else []
    backtrack(start_idx, start_sum, remaining_total, combo)
    return results


def generate_subtasks(n, prices_sorted, low, high, max_repeat, min_table, max_table):
    m = len(prices_sorted)
    subtasks = []
    def enum(idx, current_sum, remaining, combo):
        if idx >= m or remaining == 0:
            return
        p = prices_sorted[idx]
        max_take = min(max_repeat, remaining)
        for k in range(max_take + 1):
            new_combo = combo + [p] * k
            new_sum = current_sum + k * p
            new_rem = remaining - k
            if new_rem == 0:
                subtasks.append((idx + 1, new_combo, new_sum))
            else:
                if len(new_combo) < 2:
                    enum(idx + 1, new_sum, new_rem, new_combo)
                else:
                    subtasks.append((idx + 1, new_combo, new_sum))
    enum(0, 0, n, [])
    return subtasks


def task_for_n(n, prices_sorted, max_repeat, min_table, max_table,
               start_idx=0, start_combo=None, start_sum=0, max_results=None, deadline=None,
               explicit_low=None, explicit_high=None):
    pid = os.getpid()
    start = time.perf_counter()
    if explicit_low is not None and explicit_high is not None:
        low = explicit_low
        high = explicit_high
    else:
        low = 0
        high = sum(prices_sorted)
    matches = prune_and_search(prices_sorted, n, low, high, max_repeat,
                               min_table, max_table, start_idx, start_combo, start_sum,
                               max_results=max_results, deadline=deadline)
    duration = time.perf_counter() - start
    truncated = False
    if max_results is not None and len(matches) >= max_results:
        truncated = True
    if deadline is not None and time.perf_counter() > deadline:
        truncated = True
    return n, matches, duration, pid, truncated


def _get_active_group_names(history, active_groups=None):
    groups = history.get("groups", {}) if isinstance(history, dict) else {}
    candidate_names = active_groups
    if candidate_names is None:
        candidate_names = history.get("active_groups", []) if isinstance(history, dict) else []
    resolved = []
    for name in candidate_names or []:
        name = str(name)
        if name in groups and name not in resolved:
            resolved.append(name)
    if not resolved and groups:
        current_group = str(history.get("current_group") or "").strip() if isinstance(history, dict) else ""
        if current_group in groups:
            resolved = [current_group]
        else:
            resolved = [next(iter(groups))]
    return resolved


def _resolve_group_weight(group, override_weight=None):
    weight = override_weight if override_weight is not None else group.get("weight", 1.0)
    return _safe_float(weight, default=1.0, min_value=0.0, max_value=10.0) or 0.0


def _price_weight_list_to_pmf(price_weights, prices):
    normalized = _normalize_price_weights(price_weights, prices)
    if normalized is None:
        return None
    total = sum(normalized)
    if total <= 0:
        return None
    return {price: weight / total for price, weight in zip(prices, normalized)}


def _empirical_group_price_model(group, prices):
    counts = Counter()
    for auction in group.get("auctions", []) or []:
        for price in auction.get("prices", []) or []:
            if price in prices:
                counts[price] += 1

    total = sum(counts.values())
    prior_pmf = _price_weight_list_to_pmf(group.get("price_weights"), prices)
    if prior_pmf is None:
        prior_pmf = _price_weight_list_to_pmf(RED_WEIGHTS, prices)
    if prior_pmf is None:
        prior_pmf = {price: 1.0 / len(prices) for price in prices} if prices else {}

    if total <= 0:
        pseudo_mass = max(len(prices), 100)
        pseudo_counts = {price: prior_pmf.get(price, 0.0) * pseudo_mass for price in prices}
        return prior_pmf, pseudo_counts, pseudo_mass

    empirical = {price: counts[price] / total for price in prices}
    if total < MIN_RED_SAMPLES:
        blended = {
            price: RED_BLEND_WEIGHT * empirical.get(price, 0.0) + (1 - RED_BLEND_WEIGHT) * prior_pmf.get(price, 0.0)
            for price in prices
        }
        blend_total = sum(blended.values())
        pmf = {price: value / blend_total for price, value in blended.items()} if blend_total > 0 else prior_pmf
    else:
        pmf = empirical
    return pmf, dict(counts), total


def build_red_pmf(history=None, active_groups=None, group_weights=None, prices=None, return_counts=False):
    history = normalize_history_data(history if history is not None else load_history())
    prices = prices if prices is not None else RED_PRICES
    groups = history.get("groups", {})
    selected_groups = _get_active_group_names(history, active_groups)

    if not selected_groups:
        fallback = _price_weight_list_to_pmf(RED_WEIGHTS, prices)
        if fallback is None:
            fallback = {price: 1.0 / len(prices) for price in prices} if prices else {}
        if return_counts:
            pseudo_mass = max(len(prices), 100)
            pseudo_counts = {price: fallback.get(price, 0.0) * pseudo_mass for price in prices}
            return fallback, pseudo_counts
        return fallback

    combined_pmf = {price: 0.0 for price in prices}
    combined_counts = {price: 0.0 for price in prices}
    total_mix_weight = 0.0
    has_data = False

    for group_name in selected_groups:
        group = groups.get(group_name)
        if not group:
            continue
        override_weight = None
        if isinstance(group_weights, dict) and group_name in group_weights:
            override_weight = group_weights[group_name]
        mix_weight = _resolve_group_weight(group, override_weight)
        if mix_weight <= 0:
            continue
        group_pmf, group_counts, group_total = _empirical_group_price_model(group, prices)
        for price in prices:
            combined_pmf[price] += mix_weight * group_pmf.get(price, 0.0)
            combined_counts[price] += mix_weight * float(group_counts.get(price, 0.0))
        total_mix_weight += mix_weight
        has_data = has_data or group_total > 0

    if total_mix_weight <= 0:
        fallback = _price_weight_list_to_pmf(RED_WEIGHTS, prices)
        if fallback is None:
            fallback = {price: 1.0 / len(prices) for price in prices} if prices else {}
        if return_counts:
            pseudo_mass = max(len(prices), 100)
            pseudo_counts = {price: fallback.get(price, 0.0) * pseudo_mass for price in prices}
            return fallback, pseudo_counts
        return fallback

    pmf = {price: combined_pmf[price] / total_mix_weight for price in prices}
    pmf_total = sum(pmf.values())
    if pmf_total > 0:
        pmf = {price: value / pmf_total for price, value in pmf.items()}

    if return_counts:
        if not has_data:
            pseudo_mass = max(len(prices), 100)
            return pmf, {price: pmf.get(price, 0.0) * pseudo_mass for price in prices}
        return pmf, combined_counts
    return pmf


@lru_cache(maxsize=4096)
def _condition_red_pmf_cached(red_pmf_sig, red_counts_sig, known_red_prices_sig, prices_sig):
    prices = tuple(prices_sig)
    red_pmf = {price: float(prob) for price, prob in zip(prices, red_pmf_sig)}
    red_counts = {price: float(count) for price, count in zip(prices, red_counts_sig)}
    known = Counter(
        p for p in (_safe_int(value, default=None, min_value=0) for value in known_red_prices_sig)
        if p is not None and p in prices
    )
    if not known:
        return tuple((price, red_pmf.get(price, 0.0)) for price in prices)

    base_counts = {price: float(red_counts.get(price, 0.0)) for price in prices}
    if not base_counts:
        pseudo_mass = max(len(prices), 100)
        base_counts = {price: float(red_pmf.get(price, 0.0)) * pseudo_mass for price in prices}

    for price, count in known.items():
        base_counts[price] = max(0.0, base_counts.get(price, 0.0) - float(count))

    total = sum(base_counts.values())
    if total <= 0:
        return tuple((price, red_pmf.get(price, 0.0)) for price in prices)
    return tuple((price, base_counts.get(price, 0.0) / total) for price in prices)


def _condition_red_pmf(red_pmf, red_counts, known_red_prices, prices=None):
    prices = tuple(prices if prices is not None else RED_PRICES)
    known = tuple(sorted(
        p for p in (_safe_int(value, default=None, min_value=0) for value in (known_red_prices or []))
        if p is not None
    ))
    if not known:
        return red_pmf
    red_pmf_sig = tuple(round(float(red_pmf.get(price, 0.0)), 8) for price in prices)
    red_counts_sig = tuple(round(float((red_counts or {}).get(price, 0.0)), 8) for price in prices)
    conditioned = _condition_red_pmf_cached(red_pmf_sig, red_counts_sig, known, prices)
    return {price: prob for price, prob in conditioned}


def calculate_red_mean(history=None, active_groups=None, group_weights=None):
    red_pmf = build_red_pmf(history=history, active_groups=active_groups, group_weights=group_weights, prices=RED_PRICES)
    weighted_sum = sum(p * w for p, w in red_pmf.items())
    return weighted_sum


def _memory_group_file(group_name):
    safe_name = re.sub(r'[\\/:*?"<>|]', '_', str(group_name or "").strip() or HISTORY_DEFAULT_GROUP)
    return os.path.join(MEMORY_DIR, f"{safe_name}.json")


def _discover_memory_group_names():
    if not os.path.isdir(MEMORY_DIR):
        return []
    excluded = {
        os.path.basename(MEMORY_CONFIG_FILE),
        os.path.basename(LEGACY_HISTORY_FILE),
        os.path.basename(WEIGHTS_FILE),
        os.path.basename(CUSTOM_BIDS_FILE),
    }
    names = []
    for filename in os.listdir(MEMORY_DIR):
        if not filename.endswith(".json"):
            continue
        if filename in excluded:
            continue
        group_name = filename[:-5]
        if group_name and group_name not in names:
            names.append(group_name)
    return names


def _archive_legacy_history_file():
    source = LEGACY_HISTORY_FILE
    if not os.path.exists(source):
        return True
    target = source + ".migrated"
    try:
        if os.path.exists(target):
            os.remove(target)
    except OSError:
        pass
    try:
        os.rename(source, target)
        return True
    except OSError as exc:
        print(f"[ERROR] 重命名旧记忆文件失败: {exc}")
        try:
            with open(source, "r", encoding="utf-8") as source_file:
                legacy_data = source_file.read()
            with open(target, "w", encoding="utf-8") as target_file:
                target_file.write(legacy_data)
            return True
        except Exception as copy_exc:
            print(f"[ERROR] 复制旧记忆文件失败: {copy_exc}")
            return False


def _migrate_legacy_memory_storage():
    if not os.path.exists(LEGACY_HISTORY_FILE):
        return False
    legacy_history = _read_json_file(LEGACY_HISTORY_FILE, {})
    normalized = normalize_history_data(legacy_history)
    groups = normalized.get("groups", {})
    if not groups:
        groups = {HISTORY_DEFAULT_GROUP: _default_history_group(HISTORY_DEFAULT_GROUP)}
        normalized["groups"] = groups
        normalized["active_groups"] = [HISTORY_DEFAULT_GROUP]
        normalized["current_group"] = HISTORY_DEFAULT_GROUP
    for group_name, group_data in groups.items():
        if not _write_json_file(_memory_group_file(group_name), _normalize_group_payload(group_name, group_data), ensure_ascii=False, backup=True):
            raise RuntimeError(f"迁移记忆组失败: {group_name}")
    if not _write_json_file(MEMORY_CONFIG_FILE, {
        "active_groups": list(normalized.get("active_groups", []) or [HISTORY_DEFAULT_GROUP]),
        "current_group": normalized.get("current_group", HISTORY_DEFAULT_GROUP),
    }, ensure_ascii=False, backup=True):
        raise RuntimeError("迁移记忆配置失败")
    _archive_legacy_history_file()
    return True


def load_memory_config():
    config = _read_json_file(MEMORY_CONFIG_FILE, {})
    group_names = _discover_memory_group_names()

    if not group_names and os.path.exists(LEGACY_HISTORY_FILE):
        _migrate_legacy_memory_storage()
        config = _read_json_file(MEMORY_CONFIG_FILE, {})
        group_names = _discover_memory_group_names()

    if not group_names:
        default_group_name = HISTORY_DEFAULT_GROUP
        default_group = _default_history_group(default_group_name)
        if not _write_json_file(_memory_group_file(default_group_name), default_group, ensure_ascii=False, backup=True):
            raise RuntimeError("初始化默认记忆组失败")
        if not _write_json_file(MEMORY_CONFIG_FILE, {
            "active_groups": [default_group_name],
            "current_group": default_group_name,
        }, ensure_ascii=False, backup=True):
            raise RuntimeError("初始化记忆池配置失败")
        return {
            "groups": [default_group_name],
            "active_groups": [default_group_name],
            "current_group": default_group_name,
        }

    active_groups = []
    raw_active = config.get("active_groups", []) if isinstance(config, dict) else []
    for name in raw_active or []:
        group_name = _normalize_group_name(name, "")
        if group_name in group_names and group_name not in active_groups:
            active_groups.append(group_name)

    current_group = _normalize_group_name(config.get("current_group"), "") if isinstance(config, dict) else ""
    if current_group not in group_names:
        current_group = active_groups[0] if active_groups else group_names[0]

    if not active_groups:
        active_groups = [current_group]

    normalized_config = {
        "active_groups": active_groups,
        "current_group": current_group,
    }
    stored_config = {
        "active_groups": [
            _normalize_group_name(name, "")
            for name in (config.get("active_groups", []) if isinstance(config, dict) else [])
            if _normalize_group_name(name, "") in group_names
        ],
        "current_group": _normalize_group_name(config.get("current_group"), "") if isinstance(config, dict) else "",
    }
    if not isinstance(config, dict) or normalized_config != stored_config:
        _write_json_file(MEMORY_CONFIG_FILE, normalized_config, ensure_ascii=False, backup=True)

    return {
        "groups": group_names,
        "active_groups": active_groups,
        "current_group": current_group,
    }


def load_group(group_name):
    path = _memory_group_file(group_name)
    data = _read_json_file(path, _default_history_group(group_name))
    return _normalize_group_payload(group_name, data)


def save_group(group_name, group_data):
    path = _memory_group_file(group_name)
    normalized = _normalize_group_payload(group_name, group_data)
    print(f"[DEBUG] save_group 写入: {path}")
    print(f"[DEBUG] save_group group_name: {group_name}")
    print(f"[DEBUG] save_group group_data: {json.dumps(normalized, ensure_ascii=False)[:500]}")
    return _write_json_file(path, normalized, ensure_ascii=False, backup=True)


def save_memory_config(config):
    active_groups = []
    for name in (config.get("active_groups", []) if isinstance(config, dict) else []) or []:
        group_name = _normalize_group_name(name, "")
        if group_name and group_name not in active_groups:
            active_groups.append(group_name)
    current_group = _normalize_group_name(config.get("current_group"), "") if isinstance(config, dict) else ""
    payload = {
        "active_groups": active_groups,
        "current_group": current_group,
    }
    print(f"[DEBUG] save_memory_config 写入: {MEMORY_CONFIG_FILE}")
    return _write_json_file(MEMORY_CONFIG_FILE, payload, ensure_ascii=False, backup=True)


def load_history():
    config = load_memory_config()
    groups = {}
    for group_name in config["groups"]:
        groups[group_name] = load_group(group_name)
    history = {
        "schema_version": HISTORY_SCHEMA_VERSION,
        "groups": groups,
        "active_groups": list(config["active_groups"]),
        "current_group": config["current_group"],
    }
    return normalize_history_data(history)


def save_history(history):
    normalized = normalize_history_data(history)
    groups = normalized.get("groups", {})
    print(f"[DEBUG] save_history groups: {list(groups.keys())}")
    for group_name, group_data in groups.items():
        if not save_group(group_name, group_data):
            raise RuntimeError(f"记忆组保存失败: {group_name}")
    config = {
        "active_groups": normalized.get("active_groups", []),
        "current_group": normalized.get("current_group", ""),
    }
    if not save_memory_config(config):
        raise RuntimeError("记忆池配置保存失败")
    return normalized


def calculate_total_value(gold_count, gold_avg, red_count,
                          known_red_prices=None, known_gold_prices=None, red_estimate_mode="neutral"):
    return calculate_total_value_range(gold_count, gold_avg, red_count,
                                       known_red_prices or [],
                                       red_estimate_mode=red_estimate_mode)[1]


def convolve_pmfs(a, b):
    out = {}
    for x, pa in a.items():
        for y, pb in b.items():
            out[x + y] = out.get(x + y, 0.0) + pa * pb
    return out


def percentile_from_dist(dist, q):
    cum = 0.0
    for value in sorted(dist):
        cum += dist[value]
        if cum >= q - 1e-12:
            return value
    return max(dist)


_red_sum_cache = {}


def _sample_red_sum(pmf, k, n=8000, seed=20260818):
    rng = random.Random(seed)
    prices = sorted(pmf)
    weights = [pmf[p] for p in prices]
    dist = {}
    for _ in range(n):
        total = sum(rng.choices(prices, weights=weights, k=k))
        dist[total] = dist.get(total, 0) + 1
    return {total: count / n for total, count in dist.items()}


def get_red_sum_distributions(pmf, max_k):
    signature = tuple(round(pmf[p], 6) for p in sorted(pmf))
    entry = _red_sum_cache.get(signature)
    if entry is None:
        entry = {"dists": [None], "exact_upto": 0}
        _red_sum_cache[signature] = entry
    dists = entry["dists"]
    exact_upto = entry["exact_upto"]
    exact = dists[exact_upto] if exact_upto > 0 else None
    for k in range(len(dists), max_k + 1):
        if k <= RED_EXACT_LIMIT:
            if exact is None:
                exact = dict(pmf)
            else:
                exact = convolve_pmfs(exact, pmf)
            dists.append(exact)
            exact_upto = k
        else:
            dists.append(_sample_red_sum(pmf, k))
    entry["exact_upto"] = exact_upto
    return dists


def _estimate_mode_to_q(mode):
    if mode == "conservative":
        return 0.25
    if mode == "aggressive":
        return 0.75
    return None


def _condition_red_pmf_to_region(red_pmf, red_counts=None, red_region_prices=None):
    if not red_pmf:
        return {}, {}
    working_pmf = dict(red_pmf)
    working_counts = dict(red_counts or {})
    candidate_prices = tuple(sorted({
        p for p in (_safe_int(value, default=None, min_value=0) for value in (red_region_prices or []))
        if p is not None and p in working_pmf
    }))
    if candidate_prices:
        region_total = sum(float(working_pmf.get(price, 0.0)) for price in candidate_prices)
        if region_total > 0:
            working_pmf = {price: float(working_pmf.get(price, 0.0)) / region_total for price in candidate_prices}
            working_counts = {price: float(working_counts.get(price, 0.0)) for price in candidate_prices}
    return working_pmf, working_counts


def _estimate_pmf_range(pmf, red_estimate_mode="neutral"):
    if not pmf:
        return 0.0, 0.0, 0.0
    low = percentile_from_dist(pmf, 0.25)
    high = percentile_from_dist(pmf, 0.75)
    mode_q = _estimate_mode_to_q(red_estimate_mode)
    if mode_q is None:
        mid = sum(value * prob for value, prob in pmf.items())
    else:
        mid = percentile_from_dist(pmf, mode_q)
    return low, mid, high


def _estimate_unconfirmed_red_regions_totals(red_pmf, red_counts, known_red_prices, unconfirmed_red_regions, red_estimate_mode="neutral"):
    unconfirmed_low = 0.0
    unconfirmed_mid = 0.0
    unconfirmed_high = 0.0
    region_details = []
    regions = list(unconfirmed_red_regions or [])
    if not regions:
        return unconfirmed_low, unconfirmed_mid, unconfirmed_high, region_details

    conditioned_pmf = {}
    if red_pmf:
        conditioned_pmf = _condition_red_pmf(red_pmf, red_counts, known_red_prices or [], RED_PRICES)

    for region in regions:
        candidate_prices = tuple(sorted({
            price for price in (
                _safe_int(value, default=None, min_value=0) for value in (region.get("candidate_prices") or [])
            )
            if price is not None and price <= 1000000 and (not conditioned_pmf or price in conditioned_pmf)
        }))
        if not candidate_prices:
            region_details.append({
                'width': region.get('width'),
                'height': region.get('height'),
                'estimate': None,
                'low_value': None,
                'high_value': None,
                'candidate_count': 0,
            })
            continue
        if conditioned_pmf:
            region_total = sum(float(conditioned_pmf.get(price, 0.0)) for price in candidate_prices)
            if region_total <= 0:
                region_details.append({
                    'width': region.get('width'),
                    'height': region.get('height'),
                    'estimate': None,
                    'low_value': None,
                    'high_value': None,
                    'candidate_count': len(candidate_prices),
                })
                continue
            region_pmf = {price: float(conditioned_pmf.get(price, 0.0)) / region_total for price in candidate_prices}
        else:
            region_pmf = {price: 1.0 / len(candidate_prices) for price in candidate_prices}
        low = percentile_from_dist(region_pmf, 0.25)
        mid = sum(value * prob for value, prob in region_pmf.items())
        high = percentile_from_dist(region_pmf, 0.75)
        unconfirmed_low += low
        unconfirmed_mid += mid
        unconfirmed_high += high
        region_details.append({
            'width': region.get('width'),
            'height': region.get('height'),
            'estimate': round(mid),
            'low_value': round(low),
            'high_value': round(high),
            'candidate_count': len(candidate_prices),
        })
    return unconfirmed_low, unconfirmed_mid, unconfirmed_high, region_details


def _normalize_unconfirmed_red_regions(raw_regions):
    regions = []
    for item in raw_regions or []:
        if not isinstance(item, dict):
            continue
        width = _safe_int(item.get("width"), default=None, min_value=1, max_value=10)
        height = _safe_int(item.get("height"), default=None, min_value=1, max_value=25)
        if width is None or height is None:
            continue
        candidate_prices = []
        for value in item.get("candidate_prices") or []:
            price = _safe_int(value, default=None, min_value=0)
            if price is not None:
                candidate_prices.append(price)
        regions.append({
            "width": width,
            "height": height,
            "candidate_prices": tuple(sorted(set(candidate_prices))),
        })
    return regions


def _filter_gold_combos(combos, known_gold_need=None, gold_region_candidates=None, gold_total_size=None):
    filtered = list(combos or [])
    if known_gold_need:
        filtered = [
            combo for combo in filtered
            if _combo_covers_cached(tuple(_combo_prices_from_cache_entry(combo)), known_gold_need)
        ]
    normalized_region_candidates = tuple(
        tuple(candidate) for candidate in (gold_region_candidates or []) if candidate
    )
    if normalized_region_candidates:
        filtered = [
            combo for combo in filtered
            if _combo_matches_region_sets_cached(tuple(_combo_prices_from_cache_entry(combo)), normalized_region_candidates)
        ]
    if gold_total_size:
        filtered = [
            combo for combo in filtered
            if _gold_combo_size_info(tuple(_combo_prices_from_cache_entry(combo)))[1] == gold_total_size
        ]
    return filtered


def _build_analysis_result(gold_count, red_count, low_value, mid_value, high_value, combos=None, *, is_estimated=False, is_truncated=False):
    combos = list(combos or [])
    if is_estimated:
        return {
            'gold_count': gold_count,
            'red_count': red_count,
            'total_value': round(mid_value),
            'low_value': round(low_value),
            'high_value': round(high_value),
            'is_estimated': True,
            'combo_count': 0,
            'has_details': True,
            'combos': [],
            'is_truncated': False
        }

    combos_with_sizes = []
    for combo in combos[:DISPLAY_COMBOS]:
        combo_prices = tuple(_combo_prices_from_cache_entry(combo))
        sizes_list, total_size = _gold_combo_size_info(combo_prices)
        size_str = '+'.join(str(s) for s in sizes_list)
        combos_with_sizes.append({
            'prices': list(combo_prices),
            'sizes': list(sizes_list),
            'size_str': size_str,
            'total_size': total_size
        })

    return {
        'gold_count': gold_count,
        'red_count': red_count,
        'total_value': round(mid_value),
        'low_value': round(low_value),
        'high_value': round(high_value),
        'is_estimated': False,
        'combo_count': len(combos),
        'has_details': len(combos) > 0,
        'combos': combos_with_sizes,
        'is_truncated': is_truncated
    }


def _unconfirmed_red_region_signature(regions):
    signature = []
    for region in regions or []:
        if not isinstance(region, dict):
            continue
        width = _safe_int(region.get("width"), default=None, min_value=1, max_value=10)
        height = _safe_int(region.get("height"), default=None, min_value=1, max_value=25)
        if width is None or height is None:
            continue
        candidate_prices = tuple(sorted({
            price for price in (_safe_int(value, default=None, min_value=0) for value in (region.get("candidate_prices") or []))
            if price is not None
        }))
        signature.append((width, height, candidate_prices))
    return tuple(signature)


def calculate_total_value_range_with_regions(gold_count, gold_avg, red_count, known_red_prices=None, red_pmf=None,
                                             red_counts=None, red_region_prices=None, red_estimate_mode="neutral",
                                             unconfirmed_red_regions=None):
    gold_total = gold_count * gold_avg
    known = sorted(
        p for p in (_safe_int(value, default=None, min_value=0) for value in (known_red_prices or []))
        if p is not None
    )
    known_count = len(known)
    known_sum = sum(known)
    unconfirmed_regions = list(unconfirmed_red_regions or [])
    unconfirmed_low = unconfirmed_mid = unconfirmed_high = 0.0
    if unconfirmed_regions:
        unconfirmed_low, unconfirmed_mid, unconfirmed_high, _ = _estimate_unconfirmed_red_regions_totals(
            red_pmf,
            red_counts,
            known,
            unconfirmed_regions,
            red_estimate_mode,
        )

    if red_pmf:
        conditioned_pmf = _condition_red_pmf(red_pmf, red_counts, known, RED_PRICES)

        if unconfirmed_regions:
            remaining_unknown = max(0, red_count - known_count - len(unconfirmed_regions))
            if remaining_unknown > 0:
                dist = get_red_sum_distributions(conditioned_pmf, remaining_unknown)[remaining_unknown]
                remaining_low = percentile_from_dist(dist, 0.25)
                remaining_high = percentile_from_dist(dist, 0.75)
                mode_q = _estimate_mode_to_q(red_estimate_mode)
                if mode_q is None:
                    remaining_mid = sum(total * prob for total, prob in dist.items())
                else:
                    remaining_mid = percentile_from_dist(dist, mode_q)
            else:
                remaining_low = remaining_mid = remaining_high = 0.0

            return (
                gold_total + known_sum + unconfirmed_low + remaining_low,
                gold_total + known_sum + unconfirmed_mid + remaining_mid,
                gold_total + known_sum + unconfirmed_high + remaining_high,
                unconfirmed_mid,
            )

        if red_region_prices:
            working_pmf, working_counts = _condition_red_pmf_to_region(red_pmf, red_counts, red_region_prices)
            conditioned_region_pmf = _condition_red_pmf(working_pmf, working_counts, known, RED_PRICES)
            unknown_count = red_count - known_count
            if unknown_count <= 0:
                total = gold_total + known_sum
                return total, total, total, 0.0
            dist = get_red_sum_distributions(conditioned_region_pmf, unknown_count)[unknown_count]
            mode_q = _estimate_mode_to_q(red_estimate_mode)
            if mode_q is None:
                mid = sum(total * prob for total, prob in dist.items())
            else:
                mid = percentile_from_dist(dist, mode_q)
            low = percentile_from_dist(dist, 0.25)
            high = percentile_from_dist(dist, 0.75)
            return gold_total + known_sum + low, gold_total + known_sum + mid, gold_total + known_sum + high, 0.0

        unknown_count = red_count - known_count
        if unknown_count <= 0:
            total = gold_total + known_sum
            return total, total, total, 0.0
        dist = get_red_sum_distributions(conditioned_pmf, unknown_count)[unknown_count]
        mode_q = _estimate_mode_to_q(red_estimate_mode)
        if mode_q is None:
            mid = sum(total * prob for total, prob in dist.items())
        else:
            mid = percentile_from_dist(dist, mode_q)
        low = percentile_from_dist(dist, 0.25)
        high = percentile_from_dist(dist, 0.75)
        return gold_total + known_sum + low, gold_total + known_sum + mid, gold_total + known_sum + high, 0.0

    if unconfirmed_regions:
        remaining_unknown = max(0, red_count - known_count - len(unconfirmed_regions))
        if remaining_unknown > 0:
            low = remaining_unknown * UNKNOWN_RED_QUANTILES[0]
            if red_estimate_mode == "conservative":
                mid = remaining_unknown * UNKNOWN_RED_QUANTILES[0]
            elif red_estimate_mode == "aggressive":
                mid = remaining_unknown * UNKNOWN_RED_QUANTILES[2]
            else:
                mid = remaining_unknown * UNKNOWN_RED_QUANTILES[1]
            high = remaining_unknown * UNKNOWN_RED_QUANTILES[2]
        else:
            low = mid = high = 0.0

        return (
            gold_total + known_sum + unconfirmed_low + low,
            gold_total + known_sum + unconfirmed_mid + mid,
            gold_total + known_sum + unconfirmed_high + high,
            unconfirmed_mid,
        )

    unknown_count = red_count - known_count
    if unknown_count <= 0:
        total = gold_total + known_sum
        return total, total, total, 0.0
    low = unknown_count * UNKNOWN_RED_QUANTILES[0]
    if red_estimate_mode == "conservative":
        mid = unknown_count * UNKNOWN_RED_QUANTILES[0]
    elif red_estimate_mode == "aggressive":
        mid = unknown_count * UNKNOWN_RED_QUANTILES[2]
    else:
        mid = unknown_count * UNKNOWN_RED_QUANTILES[1]
    high = unknown_count * UNKNOWN_RED_QUANTILES[2]
    return gold_total + known_sum + low, gold_total + known_sum + mid, gold_total + known_sum + high, 0.0


def calculate_total_value_range(gold_count, gold_avg, red_count, known_red_prices=None, red_pmf=None,
                                red_counts=None, red_region_prices=None, red_estimate_mode="neutral"):
    low, mid, high, _ = calculate_total_value_range_with_regions(
        gold_count,
        gold_avg,
        red_count,
        known_red_prices,
        red_pmf,
        red_counts,
        red_region_prices,
        red_estimate_mode,
        None,
    )
    return low, mid, high


def _filter_cached_results(results, target_avg, total_items, purple_count,
                           known_gold_prices, known_red_prices, unknown_red_count,
                           gold_total_size, required_sizes, red_estimate_mode="neutral",
                           red_pmf=None, red_counts=None, gold_region_candidates=None,
                           red_region_prices=None, unconfirmed_red_regions=None):
    filtered_results = []
    required_set = set(required_sizes or [])
    min_gold = max(1, len(known_gold_prices))
    min_red = len(known_red_prices) + unknown_red_count + len(unconfirmed_red_regions or [])
    known_gold_need = tuple(sorted(Counter(known_gold_prices).items())) if known_gold_prices else ()
    red_pmf = red_pmf or {}
    red_counts = red_counts or {}
    gold_region_candidates = tuple(tuple(candidate) for candidate in (gold_region_candidates or []) if candidate)
    red_region_prices = tuple(sorted({
        p for p in (_safe_int(value, default=None, min_value=0) for value in (red_region_prices or []))
        if p is not None
    }))
    unconfirmed_red_regions = list(unconfirmed_red_regions or [])

    for result in results:
        gold_count = result.get('gold_count')
        if gold_count is None or (required_set and gold_count not in required_set):
            continue
        if gold_count < min_gold:
            continue

        is_estimated = bool(result.get('is_estimated'))
        if total_items is not None:
            red_count = total_items - purple_count - gold_count
        else:
            red_count = result.get('red_count')
        if red_count is None:
            red_count = result.get('red_count', 0)

        if red_count < min_red:
            continue

        if is_estimated:
            low_value, mid_value, high_value, _ = calculate_total_value_range_with_regions(
                gold_count, target_avg, red_count, known_red_prices, red_pmf, red_counts,
                red_region_prices, red_estimate_mode, unconfirmed_red_regions
            )
            filtered_results.append(_build_analysis_result(
                gold_count,
                red_count,
                low_value,
                mid_value,
                high_value,
                [],
                is_estimated=True,
                is_truncated=False,
            ))
            continue

        combos = result.get('combos', [])
        filtered_combos = _filter_gold_combos(combos, known_gold_need, gold_region_candidates, gold_total_size)

        if not filtered_combos:
            continue

        low_value, mid_value, high_value, _ = calculate_total_value_range_with_regions(
            gold_count, target_avg, red_count, known_red_prices, red_pmf, red_counts,
            red_region_prices, red_estimate_mode, unconfirmed_red_regions
        )

        filtered_results.append(_build_analysis_result(
            gold_count,
            red_count,
            low_value,
            mid_value,
            high_value,
            filtered_combos,
            is_estimated=False,
            is_truncated=result.get('is_truncated', False),
        ))

    filtered_results.sort(key=lambda x: x['gold_count'])
    return filtered_results


def search_all_gold_combinations(target_avg, sizes, deadline, double_gold=False, allow_truncation=True):
    gold_results = {}
    if not sizes:
        return gold_results

    for n in sizes:
        if n > MAX_SEARCH_SIZE:
            gold_results[n] = []

    max_n = max(sizes)
    search_prices = sorted([p * 2 if double_gold else p for p in PRICES])
    prefix_key = (bool(double_gold), max_n)
    if prefix_key not in search_prefix_cache:
        search_prefix_cache[prefix_key] = build_prefix_tables(search_prices, max_n, MAX_REPEAT)
    search_min_table, search_max_table = search_prefix_cache[prefix_key]

    if time.perf_counter() > deadline:
        gold_results['timeout'] = True
        return gold_results

    executor = get_search_executor()
    pending_futures = {}
    memo_keys = {}
    results_by_n = {n: [] for n in sizes if n <= MAX_SEARCH_SIZE}
    truncated_by_n = {n: False for n in sizes if n <= MAX_SEARCH_SIZE}
    timeout_hit = False

    for n in sizes:
        if time.perf_counter() > deadline:
            timeout_hit = True
            break

        memo_key = (round(target_avg, 2), n, double_gold, allow_truncation)
        memo_keys[n] = memo_key
        with memo_lock:
            memo_entry = combo_memo.get(memo_key)
        if memo_entry is not None:
            cached_combos, cached_truncated = memo_entry
            gold_results[n] = cached_combos
            if cached_truncated:
                gold_results[f'{n}_truncated'] = True
            continue

        target_low = n * (target_avg - ERROR_MARGIN)
        target_high = n * (target_avg + ERROR_MARGIN)
        low = math.floor(target_low)
        high = math.ceil(target_high) + 1

        if n > MAX_SEARCH_SIZE:
            prices_list = search_prices
            if len(prices_list) >= n:
                min_possible = sum(prices_list[:n])
                max_possible = sum(prices_list[-n:])
                if not (max_possible < target_low or min_possible > target_high):
                    gold_results[n] = []
            continue

        subtasks = generate_subtasks(n, search_prices, low, high, MAX_REPEAT, search_min_table, search_max_table)
        if not subtasks:
            subtasks = [(0, None, 0)]
        max_results = None if not allow_truncation else MAX_COMBOS_PER_N + 1
        for start_idx, start_combo, start_sum in subtasks:
            future = executor.submit(
                task_for_n,
                n,
                search_prices,
                MAX_REPEAT,
                search_min_table,
                search_max_table,
                start_idx,
                start_combo,
                start_sum,
                max_results,
                deadline,
                low,
                high,
            )
            pending_futures[future] = n

    if pending_futures:
        wait_timeout = max(0.1, deadline - time.perf_counter())
        try:
            for future in as_completed(pending_futures, timeout=wait_timeout):
                n = pending_futures[future]
                if truncated_by_n.get(n):
                    continue
                try:
                    result_n, matches, duration, pid, worker_truncated = future.result()
                except Exception:
                    truncated_by_n[n] = True
                    timeout_hit = True
                    continue
                if result_n != n:
                    continue

                bucket = results_by_n.setdefault(n, [])
                seen = {tuple(combo) for combo in bucket}
                for combo in matches:
                    combo_key = tuple(combo)
                    if combo_key in seen:
                        continue
                    bucket.append(sorted(combo))
                    seen.add(combo_key)
                    if allow_truncation and len(bucket) >= MAX_COMBOS_PER_N:
                        truncated_by_n[n] = True
                        break
                if worker_truncated:
                    truncated_by_n[n] = True
        except FuturesTimeoutError:
            timeout_hit = True
        finally:
            if timeout_hit:
                for future in pending_futures:
                    future.cancel()

    for n in sizes:
        if n <= MAX_SEARCH_SIZE and n in results_by_n:
            unique_matches = []
            seen = set()
            for combo in results_by_n[n]:
                combo_key = tuple(combo)
                if combo_key in seen:
                    continue
                seen.add(combo_key)
                unique_matches.append(sorted(combo))
                if allow_truncation and len(unique_matches) >= MAX_COMBOS_PER_N:
                    truncated_by_n[n] = True
                    break

            if unique_matches:
                gold_results[n] = unique_matches
            elif n not in gold_results:
                gold_results[n] = []
            if truncated_by_n.get(n):
                gold_results[f'{n}_truncated'] = True

        memo_key = memo_keys.get(n)
        if memo_key is not None and not timeout_hit and not gold_results.get('timeout', False):
            with memo_lock:
                combo_memo[memo_key] = (
                    gold_results.get(n, []),
                    bool(gold_results.get(f'{n}_truncated', False)),
                )
                _trim_cache(combo_memo)

    gold_results['timeout'] = timeout_hit or (time.perf_counter() > deadline)
    _shutdown_search_executor()
    return gold_results


# ========================== Flask路由 ==========================

@app.route('/')
def index():
    return render_template('index.html', custom_bid_values=load_custom_bids())


@app.route('/assets/<asset_name>.png', methods=['GET'])
def asset_image(asset_name):
    mapping = {
        'app-icon': APP_ICON_CANDIDATES,
        'badge': DECORATIVE_BADGE_CANDIDATES,
        'banner': BANNER_CANDIDATES,
    }
    path = _first_existing_path(mapping.get(asset_name, []))
    if not path:
        abort(404)
    return send_file(path, mimetype='image/png', conditional=False, max_age=0)


@app.route('/api/prices', methods=['GET'])
def get_prices():
    return jsonify({
        'gold_prices': PRICES,
        'gold_sizes': GOLD_SIZES,
        'gold_dimensions': GOLD_DIMENSIONS,
        'gold_names': GOLD_NAMES,
        'red_prices': RED_PRICES,
        'red_sizes': RED_SIZES_FILTERED,
        'red_dimensions': RED_DIMENSIONS,
        'red_names': RED_NAMES,
        'has_unknown': True
    })


@app.route('/api/item-image/<quality>/<int:price>', methods=['GET'])
def item_image(quality, price):
    payload = _quality_item_payload(quality)
    if payload is None:
        abort(404)
    image_path = os.path.join(payload["folder"], f"{price}.png")
    if not os.path.exists(image_path):
        abort(404)
    return send_file(image_path, mimetype='image/png', conditional=False, max_age=3600)


@app.route('/api/items/<quality>', methods=['GET'])
def get_items(quality):
    payload = _quality_item_payload(quality)
    if payload is None:
        return jsonify({'error': '无效品质'}), 400
    items = []
    for price, name, dimension, size in zip(payload["prices"], payload["names"], payload["dimensions"], payload["sizes"]):
        items.append({
            'price': price,
            'name': name,
            'dimension': list(dimension) if dimension else None,
            'size': size,
            'has_image': os.path.exists(os.path.join(payload["folder"], f"{price}.png")),
        })
    return jsonify({
        'prices': payload["prices"],
        'names': payload["names"],
        'dimensions': payload["dimensions"],
        'sizes': payload["sizes"],
        'items': items,
    })


@app.route('/api/custom_bids', methods=['GET', 'POST'])
def custom_bids_api():
    if request.method == 'GET':
        return jsonify({
            'success': True,
            'values': load_custom_bids(),
        })

    data = request.get_json(silent=True) or {}
    values = data.get('values', [])
    return jsonify({
        'success': True,
        'values': save_custom_bids(values),
    })


@app.route('/api/ocr/screen', methods=['POST'])
def ocr_screen():
    tmp_path = None
    try:
        image_file = request.files.get("image")
        if image_file is None:
            return jsonify({"error": "未收到截图文件"}), 400
        if request.content_length and request.content_length > MAX_OCR_UPLOAD_BYTES:
            return jsonify({"error": "截图文件过大"}), 413
        with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp:
            tmp_path = tmp.name
            image_file.save(tmp_path)
        lines = run_rapidocr_on_image_path(tmp_path)
        fields = extract_abc_fields_from_lines(lines)
        return jsonify({
            "success": True,
            "fields": fields,
        })
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@app.route('/api/auto_bid', methods=['POST'])
def auto_bid():
    try:
        import pyautogui
    except ImportError:
        return jsonify({"error": "未安装 pyautogui，请先 pip install pyautogui"}), 500

    data = request.get_json(silent=True) or {}
    amount = _safe_int(data.get("amount"), default=None, min_value=1)

    if amount is None:
        return jsonify({"error": "请输入出价金额"}), 400
    amount_text = "".join(ch for ch in str(amount) if ch.isdigit())
    if not amount_text:
        return jsonify({"error": "出价金额无效"}), 400

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.12

    try:
        screen_rect = _resolve_auto_bid_rect(pyautogui)
        lower_region = _ratio_region(screen_rect, 0.58, 0.50, 1.0, 1.0)
        bid_target = _find_ocr_text_center_in_region(lower_region, ["出价"])
        if bid_target is None:
            return jsonify({"error": "未找到屏幕中的“出价”按钮"}), 400
        pyautogui.click(int(round(bid_target[0])), int(round(bid_target[1])))
        time.sleep(0.55)

        clear_target = _auto_bid_keypad_point(screen_rect, "清空")
        if clear_target is None:
            return jsonify({"error": "无法定位“清空”按钮"}), 400
        pyautogui.click(*clear_target)
        time.sleep(0.08)

        def click_button(label):
            target = _auto_bid_keypad_point(screen_rect, label)
            if target is None:
                raise ValueError(f"无法定位数字键: {label}")
            pyautogui.click(*target)
            time.sleep(0.05)

        idx = 0
        while idx < len(amount_text):
            digit = amount_text[idx]
            if digit != "0":
                click_button(digit)
                idx += 1
                continue

            zero_end = idx
            while zero_end < len(amount_text) and amount_text[zero_end] == "0":
                zero_end += 1
            zero_count = zero_end - idx
            for size_label in (("0000", 4), ("00", 2), ("0", 1)):
                label, size = size_label
                while zero_count >= size:
                    click_button(label)
                    zero_count -= size
            idx = zero_end

        confirm_target = _auto_bid_confirm_point(screen_rect)
        pyautogui.click(*confirm_target)
        time.sleep(0.35)
        pyautogui.click(*confirm_target)
        return jsonify({"success": True, "completed": 1})
    except Exception as exc:
        return jsonify({"success": False, "completed": 0, "error": str(exc)}), 500

@app.route('/api/analyze', methods=['POST'])
def analyze():
    global search_cache
    global analysis_result_cache
    global analysis_broad_cache
    
    try:
        data = request.get_json(silent=True) or {}
        target_avg = float(data.get('avg') or 0)
        if target_avg <= 0:
            return jsonify({'error': '金色均价必须大于 0'}), 400

        total_items = _safe_int(data.get('total_items'), default=None, min_value=1, max_value=50)
        purple_count = _safe_int(data.get('purple_count'), default=0, min_value=0, max_value=40) or 0
        search_timeout = float(data.get('search_timeout') or 20)
        search_timeout = max(1.0, min(search_timeout, MAX_SEARCH_TIMEOUT))
        double_gold = bool(data.get('double_gold', False))
        gold_total_size = _safe_int(data.get('gold_total_size'), default=None, min_value=1)

        known_gold_prices = _parse_int_list(data.get('gold_prices', []), min_value=0, max_items=MAX_PRICE_LIST_ITEMS)
        known_red_prices, unknown_red_count = _parse_red_prices(data.get('red_prices', []))
        known_red_count = _safe_int(data.get('known_red_count'), default=0, min_value=0) or 0
        known_gold_count = _safe_int(data.get('known_gold_count'), default=0, min_value=0) or 0
        known_gold_count_from_ocr = bool(data.get('known_gold_count_from_ocr', False))
        min_gold_count = _safe_int(data.get('min_gold'), default=0, min_value=0) or 0
        min_red_count = _safe_int(data.get('min_red'), default=0, min_value=0) or 0
        red_estimate_mode = str(data.get('red_estimate_mode') or 'neutral').strip().lower()
        if red_estimate_mode not in {'conservative', 'neutral', 'aggressive'}:
            red_estimate_mode = 'neutral'

        if gold_total_size is not None and gold_total_size <= 0:
            gold_total_size = None

        known_gold_prices = [_safe_int(p, default=0, min_value=0) for p in known_gold_prices if _safe_int(p, default=None, min_value=0) is not None]
        known_red_prices = [_safe_int(p, default=0, min_value=0) for p in known_red_prices if _safe_int(p, default=None, min_value=0) is not None]
        gold_regions = _parse_region_specs(data.get('gold_regions'))
        legacy_red_regions = _parse_region_specs(data.get('red_regions'))
        unconfirmed_red_regions = _normalize_unconfirmed_red_regions(data.get('unconfirmed_red_regions'))
        gold_region_candidates = _region_candidate_sets(gold_regions, GOLD_DIMENSIONS, PRICES)
        red_region_candidates = _region_candidate_sets(legacy_red_regions, RED_DIMENSIONS, RED_PRICES)
        red_region_prices = tuple(sorted({price for candidate in red_region_candidates for price in candidate}))
        unconfirmed_red_region_sig = _unconfirmed_red_region_signature(unconfirmed_red_regions)
        history = load_history()
        history_sig = history_signature(history)
        active_group_names = _get_active_group_names(history)
        active_group_weights = _active_group_weight_map(history, active_group_names)
        red_pmf, red_counts = build_red_pmf(
            history,
            active_groups=active_group_names,
            group_weights=active_group_weights,
            prices=RED_PRICES,
            return_counts=True,
        )
        
        if double_gold and known_gold_prices:
            processed_gold_prices = []
            for p in known_gold_prices:
                p_int = _safe_int(p, default=None, min_value=0)
                if p_int is None:
                    continue
                if p_int in PRICES:
                    processed_gold_prices.append(p_int)
                else:
                    processed_gold_prices.append(p_int // 2)
            known_gold_prices = processed_gold_prices

        unknown_red_mean_value = 0.0
        unconfirmed_red_sum_value = 0.0
        unconfirmed_red_region_estimates = []
        if unconfirmed_red_regions:
            _, unconfirmed_red_sum_value, _, unconfirmed_red_region_estimates = _estimate_unconfirmed_red_regions_totals(
                red_pmf,
                red_counts,
                known_red_prices,
                unconfirmed_red_regions,
                red_estimate_mode,
            )
        if red_pmf:
            if unconfirmed_red_regions:
                unknown_red_base_pmf = _condition_red_pmf(red_pmf, red_counts, known_red_prices, RED_PRICES)
                unknown_red_mean_value = sum(price * prob for price, prob in unknown_red_base_pmf.items())
            elif red_region_prices:
                region_red_pmf, region_red_counts = _condition_red_pmf_to_region(red_pmf, red_counts, red_region_prices)
                unknown_red_base_pmf = _condition_red_pmf(region_red_pmf, region_red_counts, known_red_prices, RED_PRICES)
                unknown_red_mean_value = sum(price * prob for price, prob in unknown_red_base_pmf.items())
            else:
                unknown_red_base_pmf = _condition_red_pmf(red_pmf, red_counts, known_red_prices, RED_PRICES)
                unknown_red_mean_value = sum(price * prob for price, prob in unknown_red_base_pmf.items())
        
        min_red_from_prices = len(known_red_prices) + unknown_red_count + len(unconfirmed_red_regions)
        min_red = max(min_red_count, min_red_from_prices)
        min_gold = max(min_gold_count, len(known_gold_prices))
        final_cache_key = (
            round(target_avg, 2),
            bool(double_gold),
            total_items,
            purple_count,
            gold_total_size,
            tuple(sorted(known_gold_prices)),
            tuple(sorted(known_red_prices)),
            unknown_red_count,
            known_gold_count,
            known_red_count,
            red_estimate_mode,
            tuple(gold_region_candidates),
            red_region_prices,
            unconfirmed_red_region_sig,
            history_sig,
        )

        with cache_lock:
            cached_payload = analysis_result_cache.get(final_cache_key)
        if cached_payload is not None:
            if len(cached_payload) == 6:
                results, red_mean, unknown_red_mean, cached_total, cached_timeout, cached_warning = cached_payload
            else:
                results, red_mean, unknown_red_mean, cached_total, cached_timeout = cached_payload
                cached_warning = None
            return jsonify({
                'results': results,
                'red_mean': red_mean,
                'unknown_red_mean': unknown_red_mean,
                'unconfirmed_red_sum': round(unconfirmed_red_sum_value),
                'unconfirmed_red_region_estimates': unconfirmed_red_region_estimates,
                'total': cached_total,
                'double_gold': double_gold,
                'unknown_red_count': unknown_red_count,
                'gold_total_size': gold_total_size,
                'red_estimate_mode': red_estimate_mode,
                'cached': True,
                'timeout': cached_timeout,
                'warning': cached_warning
            })
        
        # ========== 已知件数处理（新增） ==========
        if known_gold_count > 0:
            # 用户已知金色件数，直接使用
            required_sizes = [known_gold_count]
        elif known_red_count > 0 and total_items:
            # 用户已知红色件数，金色 = 总 - 紫 - 红
            gold_count = total_items - purple_count - known_red_count
            required_sizes = [gold_count] if gold_count > 0 else []
        elif total_items:
            max_gold = total_items - purple_count
            required_sizes = list(range(max(1, min_gold), max_gold + 1)) if max_gold > 0 else []
        else:
            max_list = (total_items - purple_count) if total_items else MAX_LIST_SIZE
            required_sizes = list(range(max(1, min_gold), max_list + 1))

        broad_cache_key = (
            round(target_avg, 2),
            bool(double_gold),
            total_items,
            purple_count,
        )
        with cache_lock:
            cached_broad = analysis_broad_cache.get(broad_cache_key)
        if cached_broad is not None:
            broad_results, broad_timeout = cached_broad
            filtered_results = _filter_cached_results(
                broad_results,
                target_avg,
                total_items,
                purple_count,
                known_gold_prices,
                known_red_prices,
                unknown_red_count,
                gold_total_size,
                required_sizes,
                red_estimate_mode=red_estimate_mode,
                red_pmf=red_pmf,
                red_counts=red_counts,
                gold_region_candidates=gold_region_candidates,
                red_region_prices=red_region_prices,
                unconfirmed_red_regions=unconfirmed_red_regions,
            )
            red_mean = calculate_red_mean(history, active_groups=active_group_names, group_weights=active_group_weights)
            payload = {
                'results': filtered_results,
                'red_mean': round(red_mean),
                'unknown_red_mean': round(unknown_red_mean_value),
                'unconfirmed_red_sum': round(unconfirmed_red_sum_value),
                'total': len(filtered_results),
                'double_gold': double_gold,
                'unknown_red_count': unknown_red_count,
                'gold_total_size': gold_total_size,
                'red_estimate_mode': red_estimate_mode,
                'cached': True,
                'timeout': broad_timeout
                }
            if known_red_prices:
                history = load_history()
                current_group_name = _get_current_group_name(history)
                if _append_prices_to_group(history, current_group_name, known_red_prices, source="auto_from_analysis"):
                    save_history(history)
            return jsonify(payload)
        
        cache_key = (target_avg, double_gold, total_items, purple_count)
        
        use_cache = False
        gold_results = None

        cached_results = None
        cached_sizes = set()
        with cache_lock:
            cached_key = (
                search_cache.get('target_avg'),
                search_cache.get('double_gold'),
                search_cache.get('total_items'),
                search_cache.get('purple_count')
            )
            if cached_key == cache_key and search_cache.get('gold_results') is not None:
                cached_results = search_cache['gold_results']
                cached_sizes = set(search_cache.get('sizes', []))

        if cached_results is not None:
            missing = [s for s in required_sizes if s not in cached_sizes]
            use_cache = True
            gold_results = {k: v for k, v in cached_results.items() if isinstance(k, int) and k in required_sizes}
            if missing:
                deadline = time.perf_counter() + search_timeout
                new_results = search_all_gold_combinations(
                    target_avg, missing, deadline, double_gold, allow_truncation=not known_gold_prices
                )
                gold_results.update(new_results)
                complete_new_sizes = [
                    size for size in missing
                    if isinstance(size, int) and size in new_results and not new_results.get(f'{size}_truncated', False)
                ]
                if complete_new_sizes and not known_gold_prices:
                    with cache_lock:
                        merged_results = dict(cached_results)
                        for size in complete_new_sizes:
                            merged_results[size] = new_results[size]
                        search_cache['target_avg'] = target_avg
                        search_cache['double_gold'] = double_gold
                        search_cache['total_items'] = total_items
                        search_cache['purple_count'] = purple_count
                        search_cache['gold_results'] = merged_results
                        search_cache['sizes'] = sorted(cached_sizes.union(complete_new_sizes))
                        search_cache['timestamp'] = time.time()
        
        if not use_cache:
            deadline = time.perf_counter() + search_timeout
            gold_results = search_all_gold_combinations(
                target_avg, required_sizes, deadline, double_gold, allow_truncation=not known_gold_prices
            )
            complete_sizes = _complete_gold_sizes(gold_results)
            if complete_sizes and not known_gold_prices:
                with cache_lock:
                    search_cache['target_avg'] = target_avg
                    search_cache['double_gold'] = double_gold
                    search_cache['total_items'] = total_items
                    search_cache['purple_count'] = purple_count
                    search_cache['gold_results'] = {size: gold_results[size] for size in complete_sizes}
                    search_cache['sizes'] = complete_sizes
                    search_cache['timestamp'] = time.time()
        
        results = []
        broad_results = []
        known_gold_counter = Counter(known_gold_prices)
        warning_message = None
        
        for gold_count in required_sizes:
            if total_items:
                red_count = total_items - purple_count - gold_count
            else:
                red_count = max(known_red_count, min_red)

            if gold_count > MAX_SEARCH_SIZE:
                if red_count < min_red:
                    continue
                low_value, mid_value, high_value, _ = calculate_total_value_range_with_regions(
                    gold_count, target_avg, red_count,
                    known_red_prices, red_pmf, red_counts, red_region_prices, red_estimate_mode, unconfirmed_red_regions
                )
                estimated_result = _build_analysis_result(
                    gold_count,
                    red_count,
                    low_value,
                    mid_value,
                    high_value,
                    [],
                    is_estimated=True,
                    is_truncated=False,
                )
                results.append(estimated_result)
                broad_results.append(dict(estimated_result))
                continue

            if red_count < min_red:
                continue

            if gold_count not in gold_results:
                continue

            combos = gold_results.get(gold_count, [])
            is_truncated = gold_results.get(f'{gold_count}_truncated', False)

            known_gold_need = tuple(sorted(known_gold_counter.items())) if known_gold_counter else None
            filtered_combos = _filter_gold_combos(combos, known_gold_need, gold_region_candidates, gold_total_size)
            
            if not filtered_combos:
                continue
            
            low_value, mid_value, high_value, _ = calculate_total_value_range_with_regions(
                gold_count, target_avg, red_count,
                known_red_prices, red_pmf, red_counts, red_region_prices, red_estimate_mode, unconfirmed_red_regions
            )

            exact_result = _build_analysis_result(
                gold_count,
                red_count,
                low_value,
                mid_value,
                high_value,
                filtered_combos,
                is_estimated=False,
                is_truncated=is_truncated,
            )
            results.append(exact_result)
            broad_result = dict(exact_result)
            broad_result['combos'] = [list(_combo_prices_from_cache_entry(combo)) for combo in filtered_combos]
            broad_results.append(broad_result)
        
        results.sort(key=lambda x: x['gold_count'])
        if known_gold_prices:
            truncated_exact_sizes = [
                size for size in required_sizes
                if isinstance(size, int)
                and size <= MAX_SEARCH_SIZE
                and gold_results.get(f'{size}_truncated', False)
            ]
            if truncated_exact_sizes:
                warning_message = '包含该金价的组合可能因截断而未显示'
        if (
            not gold_total_size
            and not known_gold_prices
            and not known_red_prices
            and unknown_red_count == 0
            and known_gold_count == 0
            and known_red_count == 0
            and not gold_results.get('timeout', False)
        ):
            with cache_lock:
                analysis_broad_cache[broad_cache_key] = (broad_results, False)
                _trim_cache(analysis_broad_cache)
        red_mean = calculate_red_mean(history, active_groups=active_group_names, group_weights=active_group_weights)
        
        if known_red_prices:
            history = load_history()
            current_group_name = _get_current_group_name(history)
            if _append_prices_to_group(history, current_group_name, known_red_prices, source="auto_from_analysis"):
                save_history(history)
        
        payload = {
            'results': results,
            'red_mean': round(red_mean),
            'unknown_red_mean': round(unknown_red_mean_value),
            'unconfirmed_red_sum': round(unconfirmed_red_sum_value),
            'unconfirmed_red_region_estimates': unconfirmed_red_region_estimates,
            'total': len(results),
            'double_gold': double_gold,
            'unknown_red_count': unknown_red_count,
            'gold_total_size': gold_total_size,
            'red_estimate_mode': red_estimate_mode,
            'cached': use_cache,
            'timeout': gold_results.get('timeout', False),
            'warning': warning_message
        }
        if not gold_results.get('timeout', False):
            with cache_lock:
                analysis_result_cache[final_cache_key] = (
                    results,
                    payload['red_mean'],
                    payload['unknown_red_mean'],
                    payload['total'],
                    payload['timeout'],
                    payload['warning'],
                )
                _trim_cache(analysis_result_cache)
        return jsonify(payload)
    except Exception as e:
        return jsonify({
            'error': str(e),
            'results': [],
            'red_mean': 0,
            'total': 0,
            'double_gold': False,
            'unknown_red_count': 0,
            'gold_total_size': None,
            'cached': False
        }), 500


@app.route('/api/memory', methods=['GET'])
def get_memory():
    history = load_history()
    groups = _history_groups(history)
    active_group_names = _get_active_group_names(history)
    current_group = _get_current_group_name(history)
    active_group_weights = _active_group_weight_map(history, active_group_names)
    mixed_pmf, mixed_counts = build_red_pmf(
        history,
        active_groups=active_group_names,
        group_weights=active_group_weights,
        prices=RED_PRICES,
        return_counts=True,
    )
    return jsonify({
        'groups': [_memory_group_summary(history, group_name) for group_name in groups.keys()],
        'active_groups': active_group_names,
        'current_group': current_group,
        'mixed_red_mean': round(sum(p * w for p, w in mixed_pmf.items())) if mixed_pmf else 0,
        'mixed_price_counts': dict(sorted(mixed_counts.items())),
        'total_auctions': sum(_group_auction_count(group) for group in groups.values()),
    })


@app.route('/api/memory/add', methods=['POST'])
def add_memory():
    data = request.get_json(silent=True) or {}
    print(f"[DEBUG] add_memory 收到: {data}")
    print(f"[DEBUG] MEMORY_CONFIG_FILE = {MEMORY_CONFIG_FILE}")
    try:
        prices = _parse_int_list(data.get('prices', []), min_value=0, max_items=MAX_PRICE_LIST_ITEMS)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    if not prices:
        return jsonify({'error': '未输入有效价格'}), 400
    history = load_history()
    print(f"[DEBUG] before: {json.dumps(history, ensure_ascii=False)[:500]}")
    group_name = _normalize_group_name(data.get('group_name') or data.get('group') or history.get('current_group'))
    print(f"[DEBUG] group_name: {group_name}")
    print(f"[DEBUG] group_file = {_memory_group_file(group_name)}")
    if group_name not in _history_groups(history):
        group_name = _get_current_group_name(history)
    appended = _append_prices_to_group(history, group_name, prices)
    print(f"[DEBUG] after append: {json.dumps(history, ensure_ascii=False)[:500]}")
    print(f"[DEBUG] appended: {appended}")
    if not appended:
        return jsonify({'error': '添加失败'}), 400
    try:
        save_history(history)
    except Exception as exc:
        print(f"[DEBUG] save_history failed: {exc}")
        return jsonify({'error': f'保存失败: {exc}'}), 500
    print(f"[DEBUG] saved group file exists: {os.path.exists(_memory_group_file(group_name))}")
    print(f"[DEBUG] saved config exists: {os.path.exists(MEMORY_CONFIG_FILE)}")
    return jsonify({'success': True, 'prices': prices, 'group_name': group_name})


@app.route('/api/memory/groups', methods=['POST'])
def create_memory_group():
    history = load_history()
    data = request.get_json(silent=True) or {}
    group_name = _normalize_group_name(data.get('name'), "")
    if not group_name:
        return jsonify({'error': '请输入组名'}), 400
    groups = _history_groups(history)
    if group_name in groups:
        return jsonify({'error': '记忆组已存在'}), 400
    group = _default_history_group(group_name)
    group['weight'] = _safe_float(data.get('weight', 1.0), default=1.0, min_value=0.0, max_value=10.0) or 1.0
    groups[group_name] = group
    history['groups'] = groups
    history['current_group'] = group_name
    if bool(data.get('active', True)):
        active_groups = _get_active_group_names(history)
        if group_name not in active_groups:
            active_groups.append(group_name)
        history['active_groups'] = active_groups
    save_history(history)
    return jsonify({'success': True, 'group': _memory_group_summary(history, group_name)})


@app.route('/api/memory/groups/<group_name>/rename', methods=['PUT'])
def rename_memory_group(group_name):
    history = load_history()
    data = request.get_json(silent=True) or {}
    new_name = _normalize_group_name(data.get('name'), "")
    if not new_name:
        return jsonify({'error': '请输入新组名'}), 400
    old_path = _memory_group_file(group_name)
    new_path = _memory_group_file(new_name)
    try:
        history, renamed = _rename_history_group(history, group_name, new_name)
    except KeyError:
        return jsonify({'error': '无效组名'}), 400
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    save_history(history)
    current_paths = {_memory_group_file(name) for name in _history_groups(history).keys()}
    if old_path != new_path and old_path not in current_paths:
        try:
            os.remove(old_path)
        except OSError as exc:
            print(f"[ERROR] 删除旧记忆组文件失败: {exc}")
    return jsonify({'success': True, 'group': _memory_group_summary(history, renamed)})


@app.route('/api/memory/groups/<group_name>', methods=['DELETE'])
def delete_memory_group(group_name):
    history = load_history()
    try:
        _store_history_snapshot(history, "delete_group", {"group_name": group_name})
        history, removed, auto_created_default = _delete_history_group(history, group_name)
    except KeyError:
        return jsonify({'error': '无效组名'}), 400
    save_history(history)
    removed_path = _memory_group_file(group_name)
    current_paths = {_memory_group_file(name) for name in _history_groups(history).keys()}
    if removed_path not in current_paths:
        try:
            os.remove(removed_path)
        except OSError as exc:
            print(f"[ERROR] 删除记忆组文件失败: {exc}")
    notice = '已删除记忆组'
    if auto_created_default:
        notice = '已删除最后一个记忆组，系统已自动创建空默认组 v1.3'
    return jsonify({
        'success': True,
        'removed': group_name,
        'group': _memory_group_summary(history, _get_current_group_name(history)),
        'undo_available': True,
        'undo_message': notice + '，点击撤销可恢复',
        'auto_created_default': auto_created_default,
        'notice': notice,
    })


@app.route('/api/memory/groups/<group_name>/weight', methods=['PUT'])
def update_memory_group_weight(group_name):
    history = load_history()
    data = request.get_json(silent=True) or {}
    weight = _safe_float(data.get('weight'), default=None, min_value=0.0, max_value=10.0)
    if weight is None:
        return jsonify({'error': '请输入 0~10 之间的权重'}), 400
    groups = _history_groups(history)
    if group_name not in groups:
        return jsonify({'error': '无效组名'}), 400
    groups[group_name]['weight'] = weight
    save_history(history)
    return jsonify({'success': True, 'group': _memory_group_summary(history, group_name)})


@app.route('/api/memory/groups/<group_name>/active', methods=['PUT'])
def update_memory_group_active(group_name):
    history = load_history()
    data = request.get_json(silent=True) or {}
    active = bool(data.get('active', True))
    groups = _history_groups(history)
    if group_name not in groups:
        return jsonify({'error': '无效组名'}), 400
    active_groups = _get_active_group_names(history)
    if active and group_name not in active_groups:
        active_groups.append(group_name)
    elif not active:
        active_groups = [name for name in active_groups if name != group_name]
        if not active_groups:
            active_groups = [group_name]
            active = True
    history['active_groups'] = list(dict.fromkeys(active_groups))
    save_history(history)
    return jsonify({'success': True, 'group': _memory_group_summary(history, group_name)})


@app.route('/api/memory/current', methods=['PUT'])
def update_current_memory_group():
    history = load_history()
    data = request.get_json(silent=True) or {}
    group_name = _normalize_group_name(data.get('group_name') or data.get('name'), "")
    groups = _history_groups(history)
    if group_name not in groups:
        return jsonify({'error': '无效组名'}), 400
    _set_current_group(history, group_name)
    save_history(history)
    return jsonify({'success': True, 'current_group': group_name})


@app.route('/api/memory/delete/<group_name>/<int:idx>', methods=['DELETE'])
def delete_memory(group_name, idx):
    history = load_history()
    groups = _history_groups(history)
    group = groups.get(group_name)
    if not group:
        return jsonify({'error': '无效组名'}), 400
    auctions = group.get("auctions", [])
    if 0 <= idx < len(auctions):
        _store_history_snapshot(history, "delete_record", {"group_name": group_name, "index": idx})
        removed = auctions.pop(idx)
        group["auctions"] = auctions
        save_history(history)
        return jsonify({
            'success': True,
            'removed': removed,
            'undo_available': True,
            'undo_message': '已删除记录，点击撤销可恢复',
        })
    return jsonify({'error': '无效索引'}), 400


@app.route('/api/memory/undo', methods=['POST'])
def undo_memory_delete():
    snapshot = _pop_history_snapshot()
    if not snapshot:
        return jsonify({'error': '没有可撤销的删除操作'}), 400
    history = snapshot.get('history')
    if not isinstance(history, dict):
        return jsonify({'error': '撤销快照无效'}), 400
    save_history(history)
    return jsonify({
        'success': True,
        'restored': snapshot.get('action'),
        'target': snapshot.get('target'),
        'undo_cleared': True,
    })


@app.route('/api/memory/edit/<group_name>/<int:idx>', methods=['PUT'])
def edit_memory(group_name, idx):
    history = load_history()
    groups = _history_groups(history)
    group = groups.get(group_name)
    if not group:
        return jsonify({'error': '无效组名'}), 400
    auctions = group.get("auctions", [])
    if 0 <= idx < len(auctions):
        data = request.get_json(silent=True) or {}
        try:
            prices = _parse_int_list(data.get('prices', []), min_value=0, max_items=MAX_PRICE_LIST_ITEMS)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        if prices:
            auctions[idx]["prices"] = prices
            auctions[idx]["time"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            group["auctions"] = auctions
            save_history(history)
            return jsonify({'success': True, 'prices': prices, 'group_name': group_name})
    return jsonify({'error': '无效索引'}), 400


@app.route('/api/weights/update', methods=['POST'])
def update_weights():
    history = load_history()
    active_group_names = _get_active_group_names(history)
    groups = _history_groups(history)
    updated_groups = []
    for group_name in active_group_names:
        group = groups.get(group_name)
        if not group:
            continue
        if _group_auction_count(group) <= 0:
            continue
        group["price_weights"] = _group_weight_boosts(group, prices=RED_PRICES)
        updated_groups.append(group_name)

    if not updated_groups:
        return jsonify({'error': '当前激活组没有可更新的记忆数据'}), 400

    save_history(history)
    active_group_weights = _active_group_weight_map(history, active_group_names)
    red_mean = calculate_red_mean(history, active_groups=active_group_names, group_weights=active_group_weights)
    return jsonify({
        'success': True,
        'updated_groups': updated_groups,
        'red_mean': round(red_mean),
    })


@app.route('/api/toggle_on_top', methods=['POST'])
def toggle_on_top():
    try:
        import builtins
        toggle_func = getattr(builtins, 'toggle_top_in_process', None)
        if toggle_func:
            result = toggle_func()
            return jsonify({'success': True, 'on_top': result})
        return jsonify({'success': False, 'error': '置顶函数不可用'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


CUSTOM_BID_VALUES = load_custom_bids()
MEMORY_BOOTSTRAP = load_memory_config()


if __name__ == '__main__':
    app.run(debug=True, host='127.0.0.1', port=5000)
