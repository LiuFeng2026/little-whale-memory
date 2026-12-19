# -*- coding: utf-8 -*-
"""weekly_digest.py —— 周结：把最近 7 天的日记汇总成 Markdown，并写入识海。

放在 <你的框架目录>/scripts/ 下，与 memory.py 同级。
默认读取 <你的框架目录>/data/diaries.jsonl，输出到 data/weekly/。

用法：
  python scripts/weekly_digest.py
  python scripts/weekly_digest.py --days 7 --date 2026-01-07
  python scripts/weekly_digest.py --diary data/diaries.example.jsonl --out-dir data/weekly_test
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import memory as mem  # noqa: E402

DIARY = ROOT / "data" / "diaries.jsonl"
STATE_DIR = ROOT / "state"


def load_entries(path: Path) -> list[dict]:
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        t = str(row.get("时间", ""))[:16]
        try:
            when = dt.datetime.strptime(t, "%Y-%m-%d %H:%M")
        except Exception:
            continue
        rows.append({
            "when": when,
            "mood": row.get("心情", ""),
            "text": str(row.get("内容", "")).strip(),
            "decision": str(row.get("决定", "") or "").strip(),
            "basis": [str(x).strip() for x in (row.get("依据") or []) if str(x).strip()][:3],
            "hesitation": str(row.get("犹豫", "") or "").strip(),
        })
    return rows


EVENT_WORDS = ("第一次", "做了", "看了", "去了", "过了", "赢了", "输了",
               "开始", "完成", "决定", "答应", "学会", "一起", "遇到",
               "发现", "尝试", "终于", "结束", "买了", "换了")


def promote_events(g: dict, rows: list[dict], state_dir: Path, max_events: int = 3) -> int:
    """把日记里最像「经历」的几条抽成 L1 节点（不调用模型，规则确定）。"""
    existing = [(n.get("text") or "")[:40] for n in g["nodes"]]
    scored = []
    for r in rows:
        text = (r.get("text") or "").strip()
        if len(text) < 45 or "测试" in str(r.get("mood") or ""):
            continue
        if any(text[:18] and text[:18] in e for e in existing):
            continue
        hits = sum(1 for w in EVENT_WORDS if w in text)
        scored.append((hits * 2 + min(len(text), 120) / 60.0, r))
    scored.sort(key=lambda x: -x[0])

    added = 0
    for _score, r in scored[:max_events]:
        day = r["when"].strftime("%m-%d")
        body = re.sub(r"^(今天|今晚|昨天|昨晚|刚才)[，,]?", "", r["text"].strip())
        node_text = f"{day} {body[:120]}"
        n = mem.add_node(
            g, node_text, "important", ["经历", "周结", r.get("mood") or "日常"], "self",
            raw=body[:150], state_dir_hint=str(state_dir),
        )
        existing.append(node_text[:40])
        added += 1
        print(f"  + 经历节点 {n['id']} {node_text[:40]}…")
    return added


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--date", default="", help="以哪一天为结束（默认今天）")
    ap.add_argument("--diary", default=str(DIARY), help="日记 jsonl 路径")
    ap.add_argument("--state-dir", default=str(STATE_DIR), help="识海目录")
    ap.add_argument("--out-dir", default=str(DIARY.parent / "weekly"), help="周结输出目录")
    args = ap.parse_args()

    end = dt.datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else dt.date.today()
    start = end - dt.timedelta(days=args.days - 1)
    diary_path = Path(args.diary)
    state_dir = Path(args.state_dir)
    out_dir = Path(args.out_dir)
    rows = [r for r in load_entries(diary_path) if start <= r["when"].date() <= end]
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"周结-{start.isoformat()}_{end.isoformat()}.md"

    lines = [f"# 周结 {start.isoformat()} ~ {end.isoformat()}", "", f"共 {len(rows)} 条日记。", ""]
    for r in rows:
        mood = f" · {r['mood']}" if r["mood"] else ""
        lines.append(f"- {r['when'].strftime('%m-%d %H:%M')}{mood}｜{r['text']}")
        extra = []
        if r.get("decision"):
            extra.append(f"决定：{r['decision']}")
        if r.get("basis"):
            extra.append("依据：" + "；".join(r["basis"]))
        if r.get("hesitation"):
            extra.append(f"犹豫：{r['hesitation']}")
        if extra:
            lines.append("  - " + "　".join(extra))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"周结已写入 {out}（{len(rows)} 条）")

    if rows:
        sample = "；".join(r["text"][:30] for r in rows[:3])
        g = mem.load(state_dir)

        # 把「决定 + 依据」写进识海，用 supports 边连起来
        for r in rows:
            if not r.get("decision"):
                continue
            dec_id = mem.add_node(
                g,
                f"她决定：{r['decision']}"[:200],
                "important",
                ["决定", *(["犹豫"] if r.get("hesitation") else [])],
                "self",
                raw=(r["decision"] + (f"（犹豫：{r['hesitation']}）" if r.get("hesitation") else ""))[:150],
                state_dir_hint=str(state_dir),
            )["id"]
            for b in r.get("basis") or []:
                b_id = mem.add_node(
                    g, f"依据：{b}"[:200], "normal", ["依据", "决定依据"], "self",
                    raw=b[:150], state_dir_hint=str(state_dir),
                )["id"]
                mem.add_typed_edge(g, b_id, dec_id, 0.7, "supports")
        print("已写入决定链", sum(1 for r in rows if r.get("decision")), "条")
        mem.add_node(
            g,
            f"这一周（{start.strftime('%m-%d')}~{end.strftime('%m-%d')}）她写了 {len(rows)} 条日记：{sample}"[:200],
            "important",
            ["周结", "日记"],
            "self",
            raw=sample,
            state_dir_hint=str(state_dir),
        )
        mem.save(state_dir, g)
        print("已写入一条周结记忆")
        added = promote_events(g, rows, state_dir)
        mem.save(state_dir, g)
        print(f"已抽成 {added} 条经历节点")

        try:
            receipt = state_dir / "diary-receipt.json"
            receipt.write_text(json.dumps({
                "week": f"{start.strftime('%m-%d')}~{end.strftime('%m-%d')}",
                "entries": len(rows),
                "promoted": added,
                "at": time.strftime("%Y-%m-%d %H:%M"),
                "seen": False,
            }, ensure_ascii=False, indent=1), encoding="utf-8")
            print("已写回执", receipt)
        except Exception as exc:
            print("回执写入失败:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
