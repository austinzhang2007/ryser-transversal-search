# Ryser 猜想反例搜索 — 会话必读

找一个**没有完整横截线的 11×11 拉丁方**（n≤9 已被文献全枚举排除，11 是第一个未解决的奇数阶窗口）。Python + HiGHS MILP + python-sat + pinned 工具链 `toolchain/`（Kissat 4.0.4 / drat-trim / cake_lpr，有 manifest）。

## 先读导航（文档极多，按这个顺序）

1. 本文件 → 2. `README.md`（文献边界、每个工具一段、终止状态语义）→ 3. `research_log.md` **结尾**（902 行，只读最后一轮）→ 4. `.superpowers/sdd/progress.md`（逐任务状态）。其余 38 份 sdd md / 10 份 plans+specs 按需检索，不必通读。

## 红线

1. **`BACKEND_UNSAT`/`BACKEND_UNKNOWN`/`BLOCKER_LIMIT`/`ITERATION_LIMIT` 都不是数学证明**（README 有明确语义表）。
2. 每个候选必须带方阵 SHA-256 + `transversal_counter.py` 精确 DP 计数 + 独立 cell-SAT 对拍。
3. 产物发布遵守 README 的 dirfd/inode 原子性契约。

## 现状（2026-08-13 盘点）

- **注意口径**：`.superpowers/sdd/progress.md` 只记到 Phase 4 Task 4，但 `artifacts/` 已有 `phase5_hamming_*`（08-10）——**Phase 5 进展未入 progress.md**，别被它误导以为停在 Phase 4。
- 关键数字：文献最好已知 11 阶实例 **778** 条横截线；自研最好 **3352**（Phase 4）；08-10 外部 Kissat CEGIS 推到 101,957 blockers 后窗口最低 3389，未改善。**这条路线是否继续没有判断记录**【待确认——差距 4 倍多，是本项目最关键的悬而未决】。
- 复现命令里硬编码了 `/opt/anaconda3/bin/python`，换环境需改。
- **本项目无 git**（sdd 里每行都标注 "(no Git repository)"，是已知状态）。目录 17GB，若 git init 需先排除 `artifacts/`（183 项）与 `certificates/`（43 项），另行立项。
- 测试规模：`tests/` 335 个测试函数，整体回归上次记录 655 passed。
