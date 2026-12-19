# -*- coding: utf-8 -*-
"""memory.py —— 小鲸鱼四层记忆框架的 L1「识海」（纯标准库）。

存储：state/mind_graph.json
用法：
  python memory.py init
  python memory.py remember "对方答应周末一起看电影" --level core --tags 约定,周末 --source owner
  python memory.py recall "周末" --top 5
  python memory.py stats
  python memory.py decay
  python memory.py consolidate [--abstract]
  python memory.py eval          # 自检
  python memory.py render "查询文本"   # 输出可直接注入提示词的文本块

设计要点：
- 节点 = 一条事实；level 决定半衰期与基础权重
- source 决定加成与注入时的来源标注（owner 加倍）
- 被直接召回的节点会被强化（hits + weight），长期不用会衰减到被淘汰
- 召回 = 字面 + 稀疏图扩散（1 跳，衰减 0.6），按 score × 权重排序，低于门控丢弃
- v2.0.2：高频/身份标签不再全量两两连边；图扩散来的节点不强化
"""
from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import sys
import time
from pathlib import Path

try:  # Windows 控制台中文
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ── 常量 ────────────────────────────────────────────────────────────────
TAU_DAYS = {"core": 3650.0, "important": 30.0, "normal": 7.0}
BASE_WEIGHT = {"core": 10.0, "important": 3.0, "normal": 1.0}
OWNER_BOOST = 1.8
PRUNE_WEIGHT = 0.06
MAX_NODES = 5000
MERGE_RATIO = 0.78
GATE = 0.25
HOP_DECAY = 0.6
ALGO_VERSION = "2.0.2"
# v2.0.2 稀疏标签图：身份标签不建边；大标签不建边；每节点限 tag 边数；扩散只走一跳
NO_EDGE_TAGS = {"主人"}
TAG_EDGE_MAX_NODES = 12
TAG_EDGE_MAX_DEGREE = 6
HOP_MAX_NEIGHBORS = 4
DEFAULT_STATE_DIR = Path(os.environ.get("MIND_GRAPH_STATE_DIR", str(Path.cwd() / "state")))
GRAPH_NAME = "mind_graph.json"
SCHEMA_VERSION = 2
RAW_LIMIT = 150
ARCHIVE_DIR = "archive"
SOURCE_LABEL = {"owner": "主人说的", "self": "她自己说的", "group": "群里听来的", "web": "查到的"}


# ── 存储 ────────────────────────────────────────────────────────────────
def graph_path(state_dir: Path) -> Path:
    return Path(state_dir) / GRAPH_NAME


def empty_graph() -> dict:
    return {"version": SCHEMA_VERSION, "nodes": [], "edges": []}


def load(state_dir: Path) -> dict:
    p = graph_path(state_dir)
    if not p.exists():
        return empty_graph()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "nodes" not in data:
            raise ValueError("bad shape")
        data.setdefault("edges", [])
        data.setdefault("version", SCHEMA_VERSION)
        return data
    except Exception as exc:  # 坏文件不覆盖，抛出去让调用方决定
        raise RuntimeError(f"读取识海失败 {p}: {exc}") from exc


def save(state_dir: Path, g: dict) -> None:
    """原子写：先写临时文件再替换，避免半截 JSON。"""
    p = graph_path(state_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(g, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


# ── 权重 ────────────────────────────────────────────────────────────────
def effective_weight(node: dict, now: float | None = None) -> float:
    now = now or time.time()
    days = max(0.0, (now - float(node.get("updated") or node.get("created") or now)) / 86400.0)
    tau = TAU_DAYS.get(node.get("level", "normal"), TAU_DAYS["normal"])
    boost = OWNER_BOOST if node.get("source") == "owner" else 1.0
    return float(node.get("weight") or BASE_WEIGHT[node.get("level", "normal")]) * boost * math.exp(-days / tau)


def new_id(now: float) -> str:
    return f"n{int(now * 1000)}_{os.urandom(2).hex()}"


def add_node(g: dict, text: str, level: str = "normal", tags=None, source: str = "self", raw: str = "",
             state_dir_hint: str | None = None) -> dict:
    now = time.time()
    text = (text or "").strip()
    if not text:
        raise ValueError("text 不能为空")
    level = level if level in BASE_WEIGHT else "normal"
    if source == "owner" and "主人" not in [t.strip() for t in (tags or [])]:
        tags = list(tags or []) + ["主人"]
    source = source if source in SOURCE_LABEL else "self"
    node = {
        "id": new_id(now),
        "text": text[:200],
        "level": level,
        "tags": [t.strip() for t in (tags or []) if str(t).strip()][:8],
        "source": source,
        "created": now,
        "updated": now,
        "weight": BASE_WEIGHT[level],  # 基础权重；owner 加成只在 effective_weight 里算一次
        "hits": 0,
        "raw": (raw or text)[:RAW_LIMIT],
    }
    # 2.0：重要节点的完整原文另存一份（不进注入，只用于追溯/重建）
    if level in ("core", "important") or source == "owner":
        try:
            adir = Path(state_dir_hint or DEFAULT_STATE_DIR) / ARCHIVE_DIR
            adir.mkdir(parents=True, exist_ok=True)
            (adir / f"{node['id']}.json").write_text(
                json.dumps({"id": node["id"], "text": node["text"], "raw": node["raw"],
                            "tags": node["tags"], "source": source, "created": now},
                           ensure_ascii=False, indent=1), encoding="utf-8")
            node["archive"] = f"{ARCHIVE_DIR}/{node['id']}.json"
        except Exception:
            pass
    g["nodes"].append(node)
    if len(g["nodes"]) > MAX_NODES:
        # 超上限：按有效权重从低到高淘汰非 core
        g["nodes"].sort(key=lambda n: (n.get("level") == "core", effective_weight(n)))
        g["nodes"] = g["nodes"][-MAX_NODES:]
    rebuild_edges(g)
    return node


# ── 图 ──────────────────────────────────────────────────────────────────
def rebuild_edges(g: dict) -> None:
    """v2.0.2：稀疏标签图。

    v2.0.1 及以前对每个标签下所有节点做全量两两连边。一个 2399 节点的
    「主人」标签就会生成约 287 万条边，并把所有 owner 记忆连成一个 clique。
    v2.0.2 的约束：
      * NO_EDGE_TAGS（身份标签，如「主人」）只用于直接匹配，不建边；
      * 节点数超过 TAG_EDGE_MAX_NODES 的泛标签不建边（如「依据」「周结」）；
      * 允许建边的稀有标签按稀有度给边权（2 个节点 0.6 → 上限 0.3）；
      * 每个节点最多保留 TAG_EDGE_MAX_DEGREE 条 tag 边。
    类型化边（supports / time）不受影响。
    """
    by_tag: dict[str, list[str]] = {}
    for n in g["nodes"]:
        for t in n.get("tags") or []:
            bucket = by_tag.setdefault(t, [])
            if n["id"] not in bucket:
                bucket.append(n["id"])
    blocked = {str(t).strip().lower() for t in NO_EDGE_TAGS}
    candidates: dict[tuple[str, str], float] = {}
    for tag, ids in by_tag.items():
        if str(tag).strip().lower() in blocked:
            continue
        m = len(ids)
        if m < 2 or m > TAG_EDGE_MAX_NODES:
            continue
        # 稀有标签权重高：2 个节点 0.6，到上限 12 个节点降到 0.3
        w = round(0.6 - 0.3 * (m - 2) / max(1, TAG_EDGE_MAX_NODES - 2), 3)
        for i in range(m):
            for j in range(i + 1, m):
                a, b = sorted((ids[i], ids[j]))
                if w > candidates.get((a, b), 0.0):
                    candidates[(a, b)] = w
    # 每个节点最多 TAG_EDGE_MAX_DEGREE 条 tag 边；按权重大小先连稀有标签
    deg: dict[str, int] = {}
    tag_edges: list[list] = []
    for (a, b), w in sorted(candidates.items(), key=lambda kv: (-kv[1], kv[0])):
        if deg.get(a, 0) >= TAG_EDGE_MAX_DEGREE or deg.get(b, 0) >= TAG_EDGE_MAX_DEGREE:
            continue
        tag_edges.append([a, b, round(w, 3), "tag"])
        deg[a] = deg.get(a, 0) + 1
        deg[b] = deg.get(b, 0) + 1
    # 保留 2.0 的带类型边（supports / time），只重建 tag 边
    typed = [e for e in g.get("edges", []) if len(e) >= 4 and e[3] != "tag"]
    g["edges"] = tag_edges
    for e in typed:
        a, b = e[0], e[1]
        if not any(x[0] == a and x[1] == b and len(x) >= 4 and x[3] == e[3] for x in g["edges"]):
            g["edges"].append(e)


def add_typed_edge(g: dict, a: str, b: str, weight: float = 0.6, etype: str = "supports") -> None:
    """加一条带语义类型的边；已存在同类型同端点则不重复。"""
    if not a or not b or a == b:
        return
    for e in g["edges"]:
        if len(e) >= 4 and e[0] == a and e[1] == b and e[3] == etype:
            e[2] = max(float(e[2]), weight)
            return
    g["edges"].append([a, b, round(float(weight), 3), etype])


def neighbors(g: dict) -> dict[str, list[tuple[str, float]]]:
    """邻接表。兼容 2.0 的四元边 [a, b, w, type]。"""
    out: dict[str, list[tuple[str, float]]] = {}
    for e in g["edges"]:
        a, b, w = e[0], e[1], float(e[2])
        out.setdefault(a, []).append((b, w))
        out.setdefault(b, []).append((a, w))
    return out


# ── 召回 ────────────────────────────────────────────────────────────────
# 高频虚词：整词命中它们没有区分度，召回时直接丢掉
# （否则「她的」「我的」会把无关记忆带进来，实测召回精度会明显变差）
_STOP_CHARS = set("的了是我你他她它在和就不都也还这那一有们个上到说要去会着看给把被吗呢吧啊哦嗯很太最又再才只")


def _useful(tok: str) -> bool:
    if not tok:
        return False
    if tok.isascii():
        return len(tok) >= 2
    return any(ch not in _STOP_CHARS for ch in tok)


# 2.0：同义词扩展。用于解决「手机号」vs「号码」这类字面不匹配的漏召。
SYNONYMS = {
    "手机号": ["号码", "电话"],
    "号码": ["手机号", "电话"],
    "电话": ["手机号", "号码"],
    "名字": ["叫", "称呼"],
    "称呼": ["名字", "叫"],
    "声音": ["嗓子", "音色"],
    "音色": ["声音", "嗓子"],
    "唱歌": ["唱", "歌"],
    "住址": ["地址", "家"],
    "他的": ["主人"],
    "上周": ["这一周", "周结"],
    "最近": ["这一周", "最近"],
    "前几天": ["这一周"],
    "这周": ["这一周", "周结"],
    "主人": ["他的"],
    "地址": ["住址", "家"],
}


def expand_tokens(toks: list[str]) -> list[str]:
    out = list(toks)
    for t in toks:
        for extra in SYNONYMS.get(t, []):
            if extra not in out:
                out.append(extra)
    return out


def tokens(text: str) -> list[str]:
    text = (text or "").lower()
    words = re.findall(r"[a-z0-9_]+", text)
    # 日期区间整体保留（"10-26~11-01"），否则会被拆成 4 个数字到处乱命中
    ranges = [re.sub(r"\s+", "", x) for x in re.findall(r"\d{2}-\d{2}\s*[~～]\s*\d{2}-\d{2}", text)]
    words = ranges + words
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    bigrams = ["".join(cjk[i:i + 2]) for i in range(len(cjk) - 1)]
    trigrams = ["".join(cjk[i:i + 3]) for i in range(len(cjk) - 2)]
    # 单字中文不进索引：实测 "关""了" 会把"关于…"整类节点钓上来
    return [t for t in dict.fromkeys(words + trigrams + bigrams) if _useful(t)]


def recall(g: dict, query: str, top: int = 5) -> list[dict]:
    toks = expand_tokens(tokens(query))
    if not toks:
        return []
    now = time.time()
    score: dict[str, float] = {}
    index = {n["id"]: n for n in g["nodes"]}

    # 2.0：稀有词加权。df 越小，命中它越有区分度（"号码" 比 "她" 值钱）
    import math as _m
    hays = {n["id"]: (n.get("text", "") + " " + " ".join(n.get("tags") or [])).lower() for n in g["nodes"]}
    tag_sets = {n["id"]: {str(t).lower() for t in (n.get("tags") or [])} for n in g["nodes"]}
    df = {}
    for t in toks:
        df[t] = sum(1 for h in hays.values() if t in h)
    n_docs = max(1, len(hays))
    def _w(t: str) -> float:
        base = 2.5 if df.get(t, 0) <= 2 else (1.0 if df.get(t, 0) <= n_docs * 0.4 else 0.6)
        if any(ch.isdigit() for ch in t):   # 日期/数字通常很稀有，命中就该重
            base = max(base, 2.0)
        return base

    weight = {t: _w(t) for t in toks}

    raw: dict[str, float] = {}
    for n in g["nodes"]:
        hay = hays[n["id"]]
        tags = tag_sets[n["id"]]
        matched = 0.0
        for t in toks:
            if not t:
                continue
            if t in tags:
                matched += weight[t] * 1.5      # 标签是人工提炼过的，命中更可信
            elif t in hay:
                matched += weight[t]
        if matched:
            raw[n["id"]] = matched

    # 相对归一：用本查询的最高命中分做分母，避免"大家全是 1.0"后靠权重瞎排
    top_matched = max(raw.values()) if raw else 1.0
    score = {nid: min(1.0, v / top_matched) for nid, v in raw.items()}

    # 图扩散（v2.0.2）：只从直接字面命中的节点扩 1 跳；每个种子最多 HOP_MAX_NEIGHBORS 个邻居。
    # 2.0.1 的 2 跳会让全量 tag clique 把不相关记忆带进来，且图扩散来的节点也会被强化。
    direct_ids = set(raw)
    nb = neighbors(g)
    expanded: dict[str, float] = {}
    for nid, s in list(score.items()):
        if nid not in direct_ids:
            continue
        best_nb: dict[str, float] = {}
        for other, w in nb.get(nid, []):
            if other == nid:
                continue
            if w > best_nb.get(other, 0.0):
                best_nb[other] = w
        top_nb = sorted(best_nb.items(), key=lambda kv: (-kv[1], kv[0]))[:HOP_MAX_NEIGHBORS]
        for other, w in top_nb:
            if other in direct_ids:
                continue
            v = s * w * HOP_DECAY
            if v > expanded.get(other, 0.0):
                expanded[other] = v
    for k, v in expanded.items():
        if v > score.get(k, 0.0):
            score[k] = v

    ranked = []
    for nid, rel in score.items():
        n = index.get(nid)
        if not n:
            continue
        w = effective_weight(n, now)
        days = max(0.0, (now - float(n.get("created") or now)) / 86400.0)
        recency = 1.0 + 0.25 * math.exp(-days / 14.0)   # 新事稍微占点便宜
        final = rel * (0.5 + min(w, 12.0) / 24.0) * recency
        if final >= GATE:
            ranked.append((final, n, nid))
    ranked.sort(key=lambda x: x[0], reverse=True)
    picked = ranked[: max(1, top)]

    # 强化（v2.0.2）：只强化直接字面命中的节点；图扩散来的节点不加权、不刷新时间。
    # 2.0.1 对所有 picked 都 reinforcement，会让被 clique 带出来的无关记忆越召回越牢。
    for _, n, nid in picked:
        if nid not in direct_ids:
            continue
        n["hits"] = int(n.get("hits") or 0) + 1
        n["updated"] = now
        cap = {"core": 12.0, "important": 5.0, "normal": 2.2}.get(n.get("level", "normal"), 2.2)
        n["weight"] = round(min(cap, float(n.get("weight") or 1.0) + 0.08), 4)

    return [
        {"id": n["id"], "text": n["text"], "level": n.get("level"), "source": n.get("source"),
         "tags": n.get("tags") or [], "score": round(s, 3), "weight": round(effective_weight(n, now), 3),
         "via": "direct" if nid in direct_ids else "graph"}
        for s, n, nid in picked
    ]


def render(recall_items: list[dict], max_chars: int = 400, max_items: int = 5) -> str:
    if not recall_items:
        return ""
    # 2.0 自适应：命中很弱时少注入，别拿不相关的旧事污染上下文
    top_score = float(recall_items[0].get("score") or 0)
    if top_score < 0.30:
        max_items = min(max_items, 2)
    elif top_score < 0.45:
        max_items = min(max_items, 3)
    lines, used = [], 0
    for it in recall_items[:max_items]:
        label = SOURCE_LABEL.get(it.get("source"), "她自己说的")
        line = f"- {it['text']}（{label}）"
        if used + len(line) > max_chars:
            break
        lines.append(line)
        used += len(line)
    return "【你想到的旧事】\n" + "\n".join(lines) if lines else ""


# ── 维护 ────────────────────────────────────────────────────────────────
def decay(g: dict) -> int:
    now = time.time()
    for n in g["nodes"]:
        n["weight"] = round(effective_weight(n, now) / (OWNER_BOOST if n.get("source") == "owner" else 1.0), 4)
        n["updated"] = now
    return len(g["nodes"])


def consolidate(g: dict, abstract: bool = False) -> dict:
    now = time.time()
    before_count = len(g["nodes"])
    stats = {"merged": 0, "pruned": 0, "abstracted": 0}

    # 1) 合并近似（同 level 内，文本相似度 >= 0.78）
    nodes = sorted(g["nodes"], key=lambda n: (n.get("level") != "core", -effective_weight(n, now)))
    kept: list[dict] = []
    for n in nodes:
        dup = None
        for k in kept:
            if k.get("level") != n.get("level"):
                continue
            if difflib.SequenceMatcher(None, k["text"], n["text"]).ratio() >= MERGE_RATIO:
                dup = k
                break
        if dup:
            dup["hits"] = int(dup.get("hits") or 0) + int(n.get("hits") or 0)
            if effective_weight(n, now) > effective_weight(dup, now):
                dup["weight"] = n["weight"]
            dup["tags"] = sorted(set(dup.get("tags") or []) | set(n.get("tags") or []))
            dup["updated"] = now
            stats["merged"] += 1
        else:
            kept.append(n)

    # 2) 淘汰（非 core 且权重过低）
    alive = [n for n in kept if n.get("level") == "core" or effective_weight(n, now) >= PRUNE_WEIGHT]
    stats["pruned"] = len(kept) - len(alive)

    # 3) 可选：同标签 >=3 条抽象成一条“规律”
    if abstract:
        by_tag: dict[str, list[dict]] = {}
        for n in alive:
            for t in n.get("tags") or []:
                by_tag.setdefault(t, []).append(n)
        for tag, group in by_tag.items():
            if len(group) < 3:
                continue
            if any("规律" in (n.get("tags") or []) and tag in (n.get("tags") or []) for n in alive):
                continue
            gist = "；".join(x["text"] for x in group[:3])
            cand = f"关于「{tag}」：{gist}"[:200]

            # 2.0.1：写入前查重——和已有任一节点太像，就不生成（防止"关于X"把原文重抄一遍）
            if any(difflib.SequenceMatcher(None, n["text"], cand).ratio() >= MERGE_RATIO for n in alive):
                stats["abstract_skipped"] = stats.get("abstract_skipped", 0) + 1
                continue

            node = {
                "id": new_id(now), "text": cand,
                "level": "important", "tags": [tag, "规律"], "source": "self",
                "created": now, "updated": now, "weight": BASE_WEIGHT["important"],
                "hits": 0, "raw": gist[:150],
            }
            alive.append(node)
            stats["abstracted"] += 1

    g["nodes"] = alive
    rebuild_edges(g)

    # 2.0：同一天创建的节点连"时间边"，让"那阵子"能被一起想起
    by_day: dict[str, list[str]] = {}
    for n in alive:
        day = time.strftime("%Y-%m-%d", time.localtime(float(n.get("created") or now)))
        by_day.setdefault(day, []).append(n["id"])
    time_edges = 0
    for day, ids in by_day.items():
        if len(ids) < 2 or len(ids) > 8:
            continue
        for i in range(len(ids) - 1):
            add_typed_edge(g, ids[i], ids[i + 1], 0.4, "time")
            time_edges += 1
    stats["time_edges"] = time_edges

    # 2.0：把这次合并/淘汰写进 diff 日志，出问题能回溯
    try:
        log_path = Path(DEFAULT_STATE_DIR) / f"consolidate-{time.strftime('%Y%m%d')}.log"
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "before": before_count, "after": len(alive),
                                "stats": stats}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return stats


def stats(g: dict) -> dict:
    now = time.time()
    by_level: dict[str, int] = {}
    for n in g["nodes"]:
        by_level[n.get("level", "normal")] = by_level.get(n.get("level", "normal"), 0) + 1
    archive_dir = Path(DEFAULT_STATE_DIR) / ARCHIVE_DIR
    return {
        "version": int(g.get("version") or SCHEMA_VERSION),
        "algo_version": ALGO_VERSION,
        "raw_limit": RAW_LIMIT,
        "archived": len(list(archive_dir.glob("*.json"))) if archive_dir.exists() else 0,
        "nodes": len(g["nodes"]),
        "edges": len(g["edges"]),
        "by_level": by_level,
        "avg_weight": round(sum(effective_weight(n, now) for n in g["nodes"]) / len(g["nodes"]), 3) if g["nodes"] else 0,
    }


# ── CLI ─────────────────────────────────────────────────────────────────
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="四层记忆框架 · L1 识海")
    ap.add_argument("--state-dir", default=str(DEFAULT_STATE_DIR))
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init")
    p = sub.add_parser("remember")
    p.add_argument("text")
    p.add_argument("--level", default="normal", choices=list(BASE_WEIGHT))
    p.add_argument("--tags", default="")
    p.add_argument("--source", default="self", choices=list(SOURCE_LABEL))
    p.add_argument("--raw", default="")
    p = sub.add_parser("recall")
    p.add_argument("query")
    p.add_argument("--top", type=int, default=5)
    p = sub.add_parser("render")
    p.add_argument("query")
    p.add_argument("--top", type=int, default=5)
    p.add_argument("--max-chars", type=int, default=400)
    sub.add_parser("stats")
    sub.add_parser("rebuild-edges")
    sub.add_parser("decay")
    p = sub.add_parser("consolidate")
    p.add_argument("--abstract", action="store_true")
    sub.add_parser("eval")

    args = ap.parse_args(argv)
    sd = Path(args.state_dir)

    if args.cmd == "init":
        if graph_path(sd).exists():
            print(f"已存在：{graph_path(sd)}")
        else:
            save(sd, empty_graph())
            print(f"已创建：{graph_path(sd)}")
        return 0

    if args.cmd == "eval":
        return run_eval(sd)

    g = load(sd)
    if args.cmd == "remember":
        tags = [t for t in args.tags.split(",")] if args.tags else []
        n = add_node(g, args.text, args.level, tags, args.source, args.raw, state_dir_hint=str(sd))
        save(sd, g)
        print(f"+ {n['id']} [{n['level']}/{n['source']}] {n['text']}")
        return 0

    if args.cmd == "recall":
        items = recall(g, args.query, args.top)
        save(sd, g)  # 强化后的权重落盘
        print(json.dumps(items, ensure_ascii=False, indent=1))
        return 0

    if args.cmd == "render":
        items = recall(g, args.query, args.top)
        save(sd, g)
        block = render(items, args.max_chars, args.top)
        print(block if block else "（没有命中，不注入）")
        return 0

    if args.cmd == "stats":
        print(json.dumps(stats(g), ensure_ascii=False, indent=1))
        return 0

    if args.cmd == "rebuild-edges":
        before = len(g["edges"])
        rebuild_edges(g)
        save(sd, g)
        print(json.dumps({"edges_before": before, "edges_after": len(g["edges"]),
                          "algo_version": ALGO_VERSION}, ensure_ascii=False))
        return 0

    if args.cmd == "decay":
        n = decay(g)
        save(sd, g)
        print(f"已重算 {n} 个节点的权重")
        return 0

    if args.cmd == "consolidate":
        s = consolidate(g, abstract=args.abstract)
        save(sd, g)
        print(json.dumps(s, ensure_ascii=False))
        return 0

    return 2


def run_eval(state_dir: Path) -> int:
    """自检：临时目录里跑一遍，不碰真实识海。"""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        sd = Path(tmp)
        g = empty_graph()
        add_node(g, "对方答应周末一起看电影", "core", ["约定", "周末"], "owner", state_dir_hint=str(sd))
        add_node(g, "她怕打雷", "important", ["害怕", "天气"], "self", state_dir_hint=str(sd))
        add_node(g, "她拼完了第一幅拼图", "normal", ["游戏"], "self", state_dir_hint=str(sd))
        add_node(g, "群友说服务器又崩了", "normal", ["闲聊", "服务器"], "group", state_dir_hint=str(sd))
        save(sd, g)

        g = load(sd)
        hits = recall(g, "周末有什么约定", 3)
        assert hits, "字面召回失败"
        assert any("周末" in h["text"] for h in hits), f"召回内容不对: {hits}"

        hits2 = recall(g, "她害怕什么", 3)
        assert any("打雷" in h["text"] for h in hits2), f"语义近似召回失败: {hits2}"

        block = render(hits)
        assert block.startswith("【你想到的旧事】") and "主人说的" in block, block
        assert len(block) <= 400 + 20

        # 衰减：把时间拨回 400 天，normal 节点应接近淘汰
        old = time.time() - 400 * 86400
        for n in g["nodes"]:
            n["updated"] = old
        s = consolidate(g)
        assert s["pruned"] >= 1, f"淘汰未生效: {s}"

        st = stats(g)
        assert st["nodes"] >= 1
        print("SELF-TEST OK", json.dumps({"recall": len(hits), "stats": st}, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
