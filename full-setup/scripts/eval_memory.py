# -*- coding: utf-8 -*-
"""四层记忆框架 · 识海评测工具（公开版）

默认使用内置的合成样本，不读取任何真实记忆。
用法：
  python eval_memory.py
  python eval_memory.py --verbose
  python eval_memory.py --state-dir <你的识海目录> --eval-file <你的题目.json>

自定义题目文件格式：[{"q": "查询句", "expect": "期望文本"}, ...]
"""
from __future__ import annotations

import argparse
import copy
import json
import tempfile
from pathlib import Path

import memory as mem


DEMO_QUESTIONS = [
    ("生日是哪一天？", "3月12日"),
    ("下雨的夜晚喜欢听什么？", "钢琴曲"),
    ("去年冬天去了哪里看冰灯？", "哈尔滨"),
    ("喝咖啡有什么习惯？", "美式"),
    ("蓝色的围巾放在哪里？", "第二层"),
    ("绿萝多久浇一次水？", "周三"),
    ("大学学的是什么专业？", "图书馆学"),
    ("第一次坐飞机去了哪里？", "成都"),
    ("朋友推荐了哪部电影？", "海上钢琴师"),
    ("常用什么编程语言？", "Python"),
    ("最喜欢哪个季节？", "秋天"),
    ("周末常去哪种店？", "旧书店"),
    ("雨天喜欢煮什么茶？", "红茶"),
    ("早起第一件事是喝什么？", "温水"),
    ("周末喜欢做什么运动？", "自行车"),
]


def build_demo_graph():
    """纯虚构的合成记忆，用来演示和回归测试，不包含任何真实个人数据。"""
    g = mem.empty_graph()
    facts = [
        ("小鲸鱼的生日是3月12日", "core", ["生日", "身份"], "self"),
        ("小鲸鱼喜欢在雨夜听钢琴曲", "normal", ["音乐", "雨夜"], "self"),
        ("去年冬天去了哈尔滨看冰灯", "normal", ["旅行", "冬天"], "self"),
        ("咖啡只喝不加糖的美式", "normal", ["饮食", "咖啡"], "self"),
        ("周末喜欢沿江骑自行车", "normal", ["周末", "运动"], "self"),
        ("蓝色围巾放在衣柜第二层", "normal", ["物品", "衣服"], "self"),
        ("每周三晚上给绿萝浇水", "normal", ["植物", "家务"], "self"),
        ("大学的专业是图书馆学", "normal", ["学校", "专业"], "self"),
        ("第一次坐飞机去了成都", "normal", ["旅行", "第一次"], "self"),
        ("朋友推荐的电影是《海上钢琴师》", "normal", ["电影", "推荐"], "self"),
        ("常用编程语言是 Python", "normal", ["编程", "工具"], "self"),
        ("最喜欢的季节是秋天", "normal", ["季节", "喜好"], "self"),
        ("周末常去旧书店逛一逛", "normal", ["周末", "书"], "self"),
        ("雨天喜欢煮一壶红茶", "normal", ["饮食", "雨夜"], "self"),
        ("早起先喝一杯温水", "normal", ["早晨", "习惯"], "self"),
    ]
    # add_node 会为 core/important/owner 写入 archive；演示数据也落到临时目录，
    # 不在用户的当前目录留下任何文件。
    with tempfile.TemporaryDirectory(prefix="mindgraph_demo_") as td:
        for text, level, tags, source in facts:
            mem.add_node(g, text, level, tags, source, state_dir_hint=td)
    return g


def run_eval(g: dict, questions, top: int = 5, verbose: bool = False) -> dict:
    hits = 0
    hit1 = 0
    returned = 0
    extra = 0
    via_counts: dict[str, int] = {}
    misses = []
    for q, expect in questions:
        items = mem.recall(copy.deepcopy(g), q, top)
        texts = [it.get("text") or "" for it in items]
        rank = next((i + 1 for i, text in enumerate(texts) if expect in text), None)
        ok = rank is not None
        hits += 1 if ok else 0
        hit1 += 1 if rank == 1 else 0
        returned += len(items)
        extra += sum(1 for text in texts if expect not in text)
        for it in items:
            via = str(it.get("via") or "legacy")
            via_counts[via] = via_counts.get(via, 0) + 1
        if not ok:
            misses.append((q, expect, texts[:3]))
        if verbose:
            print(("OK  " if ok else "MISS"), q, "->", [t[:36] for t in texts[:2]])
    total = max(1, len(questions))
    result = {
        "hit": hits, "hit1": hit1, "total": len(questions),
        "avg_returned": round(returned / total, 2),
        "avg_extra": round(extra / total, 2),
        "via": via_counts,
    }
    print(f"\n命中 {hits}/{len(questions)}；首位命中 {hit1}/{len(questions)}")
    print(f"平均返回 {returned / total:.2f} 条，其中不含期望词的额外候选 {extra / total:.2f} 条")
    print(f"来源：{via_counts}")
    if misses:
        print("\n漏召：")
        for q, expect, got in misses:
            print(f"  MISS {q} 期望含「{expect}」 实际 {got}")
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--state-dir", default="", help="可选：你的识海目录（含 mind_graph.json）")
    ap.add_argument("--eval-file", default="", help="可选：自定义题目 JSON（与 --state-dir 一起用）")
    ap.add_argument("--json", action="store_true", help="输出机器可读的 JSON 结果")
    args = ap.parse_args()

    if args.state_dir:
        if not args.eval_file:
            ap.error("--state-dir 需要同时提供 --eval-file")
        g = mem.load(Path(args.state_dir))
        questions = [(str(x["q"]), str(x["expect"])) for x in
                     json.loads(Path(args.eval_file).read_text(encoding="utf-8"))]
    else:
        g = build_demo_graph()
        questions = DEMO_QUESTIONS

    result = run_eval(g, questions, args.top, args.verbose)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    return 0 if result["hit"] == result["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
