# -*- coding: utf-8 -*-
"""v2.0.2 回归测试：大标签 clique、身份标签、1 跳扩散、只强化直接命中。"""
from __future__ import annotations

import copy
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import memory as mem  # noqa: E402

_TMP_STATE = tempfile.TemporaryDirectory(prefix="mindgraph_v202_test_")


def fresh():
    return mem.empty_graph()


def add(g, text, level="normal", tags=None, source="self"):
    return mem.add_node(g, text, level, tags or [], source, state_dir_hint=_TMP_STATE.name)


def test_owner_tag_does_not_form_edges_or_recall_unrelated():
    g = fresh()
    add(g, "蓝鲸号今天发射升空", "normal", [], "owner")
    add(g, "橙子丰收装满仓库", "normal", [], "owner")
    add(g, "雪山滑雪场今日开放", "normal", [], "owner")
    add(g, "书店新到了一批编程书", "normal", [], "owner")
    assert all("主人" in n["tags"] for n in g["nodes"])
    assert not [e for e in g["edges"] if e[3] == "tag"]
    hits = mem.recall(g, "蓝鲸号发射", 5)
    assert len(hits) == 1 and "蓝鲸号" in hits[0]["text"], hits
    assert hits[0]["via"] == "direct"
    print("PASS owner tag clique excluded")


def test_2399_owner_nodes_produce_no_clique_edges():
    g = fresh()
    now = time.time()
    for i in range(2399):
        g["nodes"].append({
            "id": f"n{i}", "text": f"独立事实{i}号：编号{i}的独立记录",
            "level": "normal", "tags": ["主人"], "source": "owner",
            "created": now, "updated": now, "weight": 1.0, "hits": 0, "raw": "",
        })
    t0 = time.perf_counter()
    mem.rebuild_edges(g)
    elapsed = time.perf_counter() - t0
    assert len(g["edges"]) == 0, len(g["edges"])
    assert elapsed < 2.0, elapsed
    print(f"PASS 2399 owner nodes: 0 tag edges ({elapsed:.3f}s)")


def test_rare_tag_weights_and_degree_cap():
    g = fresh()
    ids = [add(g, f"稀有旅行记录甲{i}", "normal", ["小众旅行"])["id"] for i in range(8)]
    edges = [e for e in g["edges"] if e[3] == "tag"]
    deg = {}
    for e in edges:
        deg[e[0]] = deg.get(e[0], 0) + 1
        deg[e[1]] = deg.get(e[1], 0) + 1
    assert max(deg.values()) <= mem.TAG_EDGE_MAX_DEGREE == 6, deg
    assert len(edges) <= len(ids) * mem.TAG_EDGE_MAX_DEGREE // 2
    assert all(0.0 < e[2] < 0.6 for e in edges), edges[:2]
    print(f"PASS rare tag: {len(edges)} edges, max degree {max(deg.values())}, weight {edges[0][2]}")


def test_common_tag_is_not_linked_but_direct_match_still_works():
    g = fresh()
    for i in range(30):
        add(g, f"周结记录 item{i:02d} 号", "normal", ["周结"])
    assert not [e for e in g["edges"] if e[3] == "tag"]
    hits = mem.recall(g, "周结记录 item03 号", 5)
    assert hits and any("item03" in h["text"] for h in hits), hits
    print("PASS large generic tag: no edges; direct match works")


def test_one_hop_only_and_no_reinforcement_of_graph_neighbors():
    g = fresh()
    a = add(g, "蓝鲸号发射升空", "normal", ["接头词A"])
    aw = a["weight"]
    b = add(g, "橙子丰收装满仓库", "important", ["接头词A", "接头词B"])
    c = add(g, "雪山滑雪场今日开放", "important", ["接头词B"])
    # A-C 没有共同标签，但有 A-B-C 的两跳路径
    assert not any({e[0], e[1]} == {a["id"], c["id"]} for e in g["edges"])
    bh, bw, bu = b["hits"], b["weight"], b["updated"]
    hits = mem.recall(g, "蓝鲸号发射", 5)
    byid = {h["id"]: h for h in hits}
    assert a["id"] in byid and byid[a["id"]]["via"] == "direct"
    assert b["id"] in byid and byid[b["id"]]["via"] == "graph", hits
    assert c["id"] not in byid, "2-hop graph neighbor leaked"
    assert a["hits"] == 1 and a["weight"] == round(aw + 0.08, 4)  # direct reinforces
    assert b["hits"] == bh and b["weight"] == bw and b["updated"] == bu, (b["hits"], b["weight"], b["updated"])
    # 再次召回，图邻居依然不能借扩散强化自己
    mem.recall(g, "蓝鲸号发射", 5)
    assert b["hits"] == bh and b["weight"] == bw
    print("PASS one-hop only; graph-only neighbor not reinforced")


def test_typed_edges_survive_rebuild():
    g = fresh()
    a = add(g, "决定早睡", "important", ["决定"])
    b = add(g, "依据是明天早起", "normal", ["依据"])
    mem.add_typed_edge(g, a["id"], b["id"], 0.7, "supports")
    mem.rebuild_edges(g)
    assert any(e[3] == "supports" and e[0] == a["id"] and e[1] == b["id"] for e in g["edges"])
    print("PASS typed edges preserved")


if __name__ == "__main__":
    test_owner_tag_does_not_form_edges_or_recall_unrelated()
    test_2399_owner_nodes_produce_no_clique_edges()
    test_rare_tag_weights_and_degree_cap()
    test_common_tag_is_not_linked_but_direct_match_still_works()
    test_one_hop_only_and_no_reinforcement_of_graph_neighbors()
    test_typed_edges_survive_rebuild()
    print("ALL TESTS PASSED")
