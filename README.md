# 小鲸鱼四层记忆框架 · little-whale-memory

> 一套专门为小鲸鱼搭建的四层记忆框架：**L0 人设、L1 识海、L2 日记、L3 会话**。
> 非插件：不依赖记忆插件全局生效，不把全部记忆每轮塞进提示词，插件崩了也不会把记忆一起带走。
>
> 当前版本：**V2.0.2**｜许可证：MIT｜B站、小黑盒累计 12W+ 播放

**当前版本修复了 V2.0.1 的标签图 clique 与误强化问题。** 新部署请直接用 V2.0.2，不要按 V2.0.1 的旧算法搭建。

---

## 选哪一份？

| 你的情况 | 看这个 |
|---|---|
| 从零开始搭建完整框架 | **[`full-setup/`](full-setup/README.md)**：完整配置文档 + 角色卡模板 + 全部示例代码 + 合成评测 |
| 已经装过 V2.0.1，只想修复升级 | **[`patch-v2.0.1-to-v2.0.2/`](patch-v2.0.1-to-v2.0.2/README.md)**：补丁说明 + 新版 `memory.py` + 评测与测试 |

---

## 复制给 DSH 的话

### 从零搭建

```text
请读取 GitHub 仓库 https://github.com/LiuFeng2026/little-whale-memory 里的「小鲸鱼四层记忆框架 V2.0.2」。
先读 full-setup/README.md，然后探测我的环境、给我一份适配方案；我确认后再按文档搭建。
不要覆盖我现有的角色和记忆文件，先备份。
```

### 已有 V2.0.1，只想升级

```text
请读取 GitHub 仓库 https://github.com/LiuFeng2026/little-whale-memory 里的
patch-v2.0.1-to-v2.0.2/README.md，按说明帮我把记忆框架升级到 V2.0.2。
先备份 state/mind_graph.json，再替换 memory.py 并运行 rebuild-edges。
```

如果 DSH 当前不能直接访问网络，可以在 GitHub 网页点 **Code → Download ZIP**，解压后把本地目录告诉 DSH。

---

## 手动下载

```text
git clone https://github.com/LiuFeng2026/little-whale-memory.git
```

也可以在 GitHub 仓库首页点 **Code → Download ZIP**，不需要装 git。

---

## 仓库结构

```text
little-whale-memory/
├─ README.md                       本文件：两份入口的导航
├─ LICENSE                         MIT
├─ full-setup/                     从零搭建完整版
│  ├─ README.md                    完整配置文档（V2.0.2）
│  ├─ roles/                       人格卡 + 操作手册 + 合并脚本
│  ├─ scripts/
│  │  ├─ memory.py                 L1 识海（v2.0.2）
│  │  ├─ weekly_digest.py          周结 / 决定链 / 经历抽取
│  │  ├─ eval_memory.py            合成评测
│  │  └─ test_memory_v202.py       回归与压力测试
│  └─ data/diaries.example.jsonl   虚构日记样例
└─ patch-v2.0.1-to-v2.0.2/         V2.0.1 → V2.0.2 补丁
   ├─ README.md                    修复说明与升级步骤
   ├─ memory.py                    新版脚本
   ├─ eval_memory.py               新版评测
   └─ test_memory_v202.py          回归测试
```

`full-setup/` 和 `patch-v2.0.1-to-v2.0.2/` 是两条路线，**二选一**，不要同时往一个目录里覆盖。

---

## V2.0.2 修了什么

V2.0.1 把每个标签下的所有节点两两连边；`source == "owner"` 的每条记忆都会自动带「主人」标签，2399 条 owner 记忆会生成 **2,876,401 条边**，并且两跳扩散会把无关记忆带出来、再误强化它们。

V2.0.2：

- 「主人」身份标签不再建边，只做直接匹配；
- 节点数超过 12 的泛标签不建 tag 边；稀有标签边权 0.6 → 0.3；每节点最多 6 条 tag 边；
- 只从直接命中节点扩 1 跳，每种子最多 4 邻居；
- 只强化直接命中的节点，`via == "graph"` 不强化；
- `eval_memory.py` 增加首位命中、平均返回条数、平均额外候选、`via` 来源统计；
- 新增 `rebuild-edges`：只重建标签边，不动 `supports` / `time` 边，不触发合并、淘汰或衰减。

详细数字、迁移方法和自测请分别看两个子目录的 README。

---

## 反馈与许可

- 问题反馈：[GitHub Issues](https://github.com/LiuFeng2026/little-whale-memory/issues)
- 许可证：见 [LICENSE](LICENSE)（MIT）
