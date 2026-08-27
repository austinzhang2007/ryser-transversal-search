# Research Log

所有时间为 UTC；随机实验必须记录种子。正数结果一律记作“低横截线数
候选”，不得记作反例。

## 2026-07-25：状态核验

### 原始/权威资料

1. B. D. McKay, J. C. McLeod, I. M. Wanless, *The number of
   transversals in a Latin square*, Designs, Codes and Cryptography 40
   (2006), 269–284, DOI `10.1007/s10623-006-0012-8`.
   - 原文 §4：9 阶的 115,618,721,533 个同位类全部计数。
   - 第一作者和第三作者的程序独立重复，合计各约 2 GHz-years。
   - 9 阶最小值 68，最小主类唯一。
2. I. M. Wanless 作者数据页，
   `https://users.monash.edu.au/~iwanless/data/transversals/`.
   - `LS9fewtrans` 标注 68，fewest possible。
   - `LS11fewtrans` 标注 778，fewest known，明确未声称最小。
3. D. Best, I. M. Wanless, *What did Ryser Conjecture?*,
   `arXiv:1801.02893`.
   - 核对 1967 原文：奇数阶完整横截线猜想确为 Ryser 的陈述。
4. R. Montgomery, *A proof of the Ryser-Brualdi-Stein conjecture for
   large even n*, `arXiv:2310.19779`.
   - 证明充分大阶存在长度 `n-1` 的部分横截线；未解决奇数阶完整横截线。

### 状态结论

- Ryser 奇数阶完整横截线猜想仍开放。
- 所有奇数阶 `n≤9` 已验证。
- 9 阶最小横截线数精确为 68。
- 11 阶是第一个未解决的奇数阶计算窗口。

### 初始记录

- 工作区起初为空且不是 Git 仓库。
- Python：CPython 3.13.9（`/opt/anaconda3/bin/python`，Clang 20.1.8）。
- 未预装 `cadical`、`kissat`、`minisat`、`drat-trim` 或 Python SAT 包。
- 证书实现选择：标准库 cell-CNF + DPLL + RUP-only DRAT；若出现零候选，
  最终仍要求外部 DRAT checker 复核。

## 实验表

后续每次运行追加：UTC 时间、程序版本/文件哈希、算法、种子、参数、起点
SHA-256、起始精确 `T(L)`、最佳精确 `T(L)`、最佳方阵 SHA-256、步数、
耗时和终止原因。

## 2026-07-24T17:31:50Z：第一轮计算

### 9 阶 68 条复现

- 输入：`tests/data/order9_min68.txt`
- 规范方阵 SHA-256：
  `8ef3b7b37b76bc7c149f9d7c01cee66b96425934cad1610aa4fa06741c7ac387`
- 拉丁检查：通过，阶数 9。
- 行 mask DP：`T(L)=68`；9,768 个聚合状态，14,077 次有效状态转移。
- 独立 cell-SAT：`SAT`；见证列排列
  `[7,8,1,3,6,2,4,5,0]`。
- DIMACS：`artifacts/order9_min68.cnf`，SHA-256
  `69d46c9a2b34901abd8f11469f9dcf96669d07e5fb59bcea0689cbe3ba6bcbe9`。

结论：精确计数与独立存在性检查一致，复现文献值 68。

### 11 阶基线

命令：

```text
/opt/anaconda3/bin/python baseline_experiments.py --order 11 \
  --random-samples 100 --seed 2026072501 \
  --literature tests/data/order11_wanless_778.txt \
  --output artifacts/baseline_order11.json
```

- \(Z_{11}\)：37,851。
- 仿射方 `L(r,c)=2r+3c mod 11` 规范化后与 \(Z_{11}\) 相同：37,851。
- Wanless 公开方阵：778。
- 100 个随机化精确补全：最小 3,352，最大 3,691，均值 3,493.48，
  中位数 3,486.5。
- 随机样本最低值 3,352 的样本种子：
  `2319425504811773793`；规范方阵 SHA-256：
  `12e16ccbf4be44bca7ac68bf676d5f3da7452805d1c5906e95242681f35210d7`。
- 报告 SHA-256：
  `0afccdf89cc074b47df5cf8db6466742620dc332fa6a42f6f3181d5ba2f2e007`。

随机补全是固定种子的随机回溯分布，不声称在所有拉丁方上均匀。
生成器对候选集合排序后再用 PRNG 选择，因而固定 Python 实现和输入哈希
时可逐样本复现；报告本身记录完整命令、解释器、平台、源码与输入哈希。

### A 路线：Latin cycle-bitrade 搜索

移动包括两行或两列相对置换中任意非空、非全体循环并集；长度 2 的移动
即 intercalate，长度 3–9 及多循环并集是更一般的两行/两列 bitrade。每次
接受后重新规范化并检查拉丁性质，记录分数始终是精确 DP 值。

1. 公开 778 方阵的完整 cycle/composite-cycle 一跳邻域有 364 个移动；
   全部精确评分后没有改善，最佳仍是起点 778，最低被接受邻居为 784。
2. 第一组退火/tabu：
   - 种子 `2026072511..2026072514`；
   - 各 500 步，温度 80，冷却 0.999，tabu 96，每步 2 个候选；
   - 共接受 560 次，四次最终值为 854、816、906、918；
   - 最佳均为起点 778。
3. 第二组较长轨迹：
   - 种子 `2026072521..2026072524`；
   - 各 750 步，温度 100，冷却 0.9993，tabu 128，每步 2 个候选；
   - 共接受 924 次，四次最终值为 878、844、778、880；
   - 最佳仍为 778。

4. 从 100 个随机基线中的最低方阵 3,352 出发：
   - 方阵生成种子 `2319425504811773793`，搜索种子 `2026072531`；
   - 300 步，600 次精确评分，接受 240 次；
   - 第 201 步降至 3,308，最终值 3,331；
   - 最佳方阵 SHA-256：
     `4cbd5e10ead7ffd986f227a736b64e6edbf91379e68379aa8d1c30cac3c47f69`。

合计：5,301 步、10,964 次精确邻居评分、1,725 次接受移动；未发现
`T(L)<778`。汇总报告 SHA-256 为
`3d79bfa7c8b6e5860d832ed3b826166328fed479f4447e3ae05803ddbfca9cc1`。
随机起点运行说明搜索器确实能降低目标值，但这仍是一条本轮
未突破公开记录的失败路线，不构成 778 为全局最小值的证据。
本轮第一版只落地了 exact-scored simulated annealing、tabu 与完整两行/
两列 cycle-bitrade 邻域；遗传搜索、LNS 和 PatternBoost 尚未进入可报告的
实验，因此不把它们列作已执行方法。

### B 路线：精确回溯 CEGIS 原型

命令：

```text
/opt/anaconda3/bin/python cegis_search.py --order 11 --iterations 200 \
  --seed 2026072503 --max-master-nodes 5000000 \
  --output artifacts/cegis_order11_200.json \
  --best-square artifacts/cegis_best_order11.txt
```

- 完成 200 轮并累计 200 个互异横截线位置 blocker。
- 每轮主方阵都由完整拉丁回溯模型生成并精确满足全部既有 blocker。
- 检查器每轮都找到新的 SAT 横截线；未出现 UNSAT。
- 轮内最低精确计数 3,326，SHA-256
  `a04afa9a1def9dbe40566caf785c1d18812babbc9dedced404328c589719bf88`。
- 报告 SHA-256：
  `f459881aa8b5e96f15131b1c283b6a2ee1f89d4741227e2eb0d0f34bc5527965`。

这证明 CEGIS 数据流与 blocker 语义已实际闭环；它没有证明主问题，也尚未
比较 CP-SAT/QBF 后端。

### UNSAT/DRAT 管线回归

在 `tests/data/order2_no_transversal.txt` 上：

- DP：0。
- cell-CNF：12 个子句，UNSAT。
- DPLL：1 次决策，生成 3 个 RUP 添加子句，最后为空子句。
- `drat_rup_checker.py` 逐条独立 RUP 重放：通过；该模块不导入
  `transversal_sat.py`，也不复用其 unit-propagation 实现。
- CNF SHA-256：
  `13d09cc059901d21923ae4ba47d5d963a0958f11f21d47bab2b24b05f9ff8891`。
- DRAT SHA-256：
  `8a8df8664479f48f8d6e3a0ea56b8a104cfd0b0611511addc38149985faf7450`。

最终 11 阶反例若出现，仍必须再用外部 DRAT/LRAT checker；内置重放本身
不能作为唯一证书审查者。

### 回归、可复现性与审查

- 全测试：`56 passed in 11.21s`。
- 九个核心 Python 文件通过 `compileall`。
- 测试覆盖拉丁格式与规范化、无效方阵、9 阶 68、DP 与 brute force
  对拍、SAT 见证、UNSAT proof 重放、trade 保持拉丁性质、CEGIS blocker
  语义、固定种子生成和 provenance。
- 重新生成的 baseline、CEGIS 与每个 trade 运行 JSON 均内嵌命令、CPython
  版本、平台、工作目录、源码 SHA-256 和输入 SHA-256。
- `artifacts/manifest.json` 汇总本轮源码、测试、输入和科学产物的 SHA-256。
- 独立只读代码审查另用随机 `n=1..7` 方阵将 DP/SAT 对拍，并用 4,000 个
  小 CNF 检查 proof 生成与重放；未发现数学或编码正确性缺陷。审查提出的
  类型检查、二阶基线、集合顺序、陈旧 proof 目标和 provenance 问题均已修复。

### 当前最低 11 阶方阵

规范方阵 SHA-256：
`6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c`

```text
0 1 2 3 4 5 6 7 8 9 10
1 0 7 10 2 6 5 3 9 8 4
2 7 0 9 1 4 10 8 6 3 5
3 10 8 1 6 2 4 9 7 5 0
4 2 1 5 7 9 8 0 3 10 6
5 6 4 2 8 3 7 10 1 0 9
6 5 10 4 9 7 3 2 0 1 8
7 3 9 8 0 10 2 4 5 6 1
8 9 5 7 3 0 1 6 10 4 2
9 8 3 6 10 1 0 5 4 2 7
10 4 6 0 5 8 9 1 2 7 3
```

- 拉丁检查：通过。
- DP：`T(L)=778`；140,365 个聚合状态，260,128 次有效状态转移。
- cell-SAT：`SAT`；见证列排列
  `[9,7,10,1,6,2,0,4,3,5,8]`。
- DIMACS SHA-256：
  `5046b36ad756a8f0adb27b58592470be9296f41b5a99e308a8c4a4b62c0c5cc2`。

**本轮没有找到横截线数为零的 11 阶方阵；当前最低 778 是低计数实例，
不是反例。**

## 2026-07-24T18:57:48Z：Phase 2 多线 LNS、PatternBoost 与 MILP CEGIS

### 多线候选扫描

首个严格按约定的一步扫描命令：

```text
/opt/anaconda3/bin/python patternboost_search.py artifacts/best_order11.txt
  --seed 2026072601 --steps 1 --pool-size 100
  --exact-candidates-per-step 100 --temperature 1 --cooling 1
  --intensification-interval 0 --intensification-steps 0
  --output artifacts/phase2_lns_scan.json
  --best-square artifacts/phase2_lns_scan_best.txt
```

生成器在这一步只返回 63 个 SHA-256 互异候选，因此实际只有 63 个 exact
label，未把请求的 100 伪报为已完成。补扫使用全新路径：

```text
/opt/anaconda3/bin/python patternboost_search.py artifacts/best_order11.txt
  --seed 2026072602 --steps 2 --pool-size 100
  --exact-candidates-per-step 100 --temperature 1 --cooling 1
  --intensification-interval 0 --intensification-steps 0
  --output artifacts/phase2_lns_scan_supplement.json
  --best-square artifacts/phase2_lns_scan_supplement.txt
```

- 首扫：63 个 exact label，替代候选范围 `2169..3943`，耗时
  `1.784930 s`。
- 补扫：200 个 exact label，替代候选范围 `3001..3673`，耗时
  `16.756495 s`。
- 两份报告合计 263 个 label；每条 `labeled_examples[*].sha256` 均为
  规范化后候选方阵的 SHA-256，按该字段去重后仍为 263；完整逐候选计数
  和方阵保存在两个 JSON 的 `labeled_examples` 中。
- 全部替代候选最低 `2169`；包含起点时最低仍为 `778`，规范方阵
  SHA-256 为
  `6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c`。
- 报告 SHA-256：首扫
  `dd001e86f911c304b85497a44d21e8baef84d9cf8f579979baf0073980feb532`；
  补扫
  `2a528e3c3fb8951b422fdb8758abb18d4988baff89d9ab2797d5acc55bfccc86`。

### 四条固定种子 PatternBoost 轨迹

四条命令只在种子、运行号和输出路径上不同：

```text
/opt/anaconda3/bin/python patternboost_search.py artifacts/best_order11.txt
  --seed 2026072611 --steps 125 --pool-size 16
  --exact-candidates-per-step 4 --temperature 1200 --cooling 0.995
  --tabu-tenure 128 --max-nodes 200000
  --intensification-interval 25 --intensification-steps 50
  --output artifacts/patternboost_order11_run1.json
  --best-square artifacts/patternboost_order11_run1_best.txt
```

其余种子为 `2026072612..2026072614`，对应 `run2..run4`。四条均完整达到
125 步、以 `step_limit` 终止；每条恰有 500 个外层 exact label、2,000
次强化 exact 评估、125 个显式探索标签、117 个模型排序步骤和 5 次强化。

| run | seed | 最终 `T` | 最低 `T` | 接受移动 | 耗时（秒） | JSON SHA-256 |
|---:|---:|---:|---:|---:|---:|:---|
| 1 | 2026072611 | 3238 | 778 | 357 | 306.145835 | `1a4c10f372be2e20dc47c329d58d213a8b2e0a875a4e7ffca088d085fe3fbc37` |
| 2 | 2026072612 | 3273 | 778 | 355 | 306.901246 | `7cbcfb6e3958cbb3dc2d2424f3218dbedadc087f3114f12a09c36a43934f39ad` |
| 3 | 2026072613 | 3253 | 778 | 364 | 306.986864 | `adaddea6ca477f49b8277e4d516e00714363613c21263dc846c31e354c97d566` |
| 4 | 2026072614 | 3263 | 778 | 362 | 303.797920 | `76db3c0c223df7b354fdf17c05ba8334c097756c85bc1d6aaf58373a0a4eab2b` |

四条外层 exact label 总计恰为 2,000，达到预算门槛；强化 exact 评估另计
8,000 次。没有一条改善起点，因此不把模型预测解释为科学结果，也无需
追加种子。冻结的 Phase 2 最低方阵为
`artifacts/patternboost_best_order11.txt`，文件 SHA-256 与上述规范方阵
SHA-256 同为
`6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c`。

### SciPy/HiGHS MILP CEGIS

命令：

```text
/opt/anaconda3/bin/python milp_cegis.py --order 11 --max-blockers 300
  --objective-seed 2026072604 --time-limit 10 --node-limit 50000
  --mip-rel-gap 0 --output artifacts/milp_cegis_order11.json
  --best-square artifacts/milp_cegis_order11_best.txt
```

- 完成 8 轮并累计 8 个不同 blocker；前 7 轮 HiGHS 状态为 `OPTIMAL`，
  第 8 轮为 `LIMIT_REACHED`，整体状态 `BACKEND_LIMIT_REACHED`。
- 每个可用候选都通过拉丁检查、完整 DP 计数和独立 cell-SAT 见证检查。
- 八轮 exact 计数为
  `3553, 3623, 3475, 3486, 3546, 3553, 3539, 3507`；最低 `3475`。
- 总耗时 `59.894963 s`；报告 SHA-256
  `5fea92ef8f8196a88fea70b0d455d24861daf3ade3b5f087c9502e2ffe288769`。
- 最低 MILP 候选文件 SHA-256
  `01c8febb16ec83d87792f1662857fa3ea86638196aec1a435b17500cfd3782ce`。

`LIMIT_REACHED` 只记录后端资源停止，不是数学不可行、穷举或 Ryser 猜想
证明；即使后端返回 `infeasible`，也不会把浮点 MILP 状态当作证明。

### Phase 2 全局最低的 fresh 独立核验

对 `artifacts/best_order11.txt` 重新运行：

```text
/opt/anaconda3/bin/python latin_verifier.py artifacts/best_order11.txt
/opt/anaconda3/bin/python transversal_counter.py artifacts/best_order11.txt --json
/opt/anaconda3/bin/python transversal_sat.py artifacts/best_order11.txt --json
```

- 拉丁检查：`LATIN order=11`。
- 完整行-mask DP：`T(L)=778`，140,365 个聚合状态、260,128 次有效转移。
- 独立 cell-SAT：`SAT`，见证列排列
  `[9,7,10,1,6,2,0,4,3,5,8]`，130 次决策、23,356 次传播。
- 因计数为正，没有触发零候选的 CNF/DRAT 证书 gate。

### 尚未实现或不可用的后端

- `ortools` 不可导入，仓库没有 CP-SAT 主模型实现。
- `pysat` 不可导入，仓库没有 PySAT 后端实现。
- 未发现 `depqbf`、`caqe` 或 `qute`，仓库也没有 QBF 编码/后端实现。
- 因此 Phase 2 只报告实际运行的标准库 DP/cell-SAT、PatternBoost 和
  SciPy/HiGHS MILP，不模拟 CP-SAT、PySAT 或 QBF 的比较结果。

结论：Phase 2 没有找到 `T(L)<778`，更没有找到零横截线方阵；`778`
仍只是当前搜索所得低计数实例，不是全局最小证明。

### Phase 2 最终回归

- `/opt/anaconda3/bin/python -m pytest -q`：`123 passed in 14.57s`。
- `/opt/anaconda3/bin/python -m compileall -q .`：退出码 0，无诊断输出。

## 2026-07-30：最终代码审查后的安全加固

独立最终审查重新计算了全部 2,263 个 Phase 2 exact label，并在 48 个
`n≤6` 小阶拉丁方上做列排列穷举、DP 和 cell-SAT 三方对拍；未发现计数、
blocker 或实验数据错误。审查指出若干科研 CLI 会覆盖已有输出，且部分已
实际验证的边界尚未固化为回归测试。

本次只改动 CLI 写出边界、测试和文档，不改动候选生成、接受规则、精确
计数、SAT、MILP 编码或历史实验 JSON/TXT：

- `patternboost_search.py`、`latin_trade_search.py`、
  `baseline_experiments.py`、`cegis_search.py` 和
  `transversal_sat.py` 现在会在计算前统一拒绝已有目标、输入/输出别名和
  任意输出间别名，并用 exclusive-create 写文件；
- 增加独立列排列 oracle、完整 PatternBoost 轨迹跨
  `PYTHONHASHSEED` 复现、`k=2` LNS/cycle-trade 等价、order-5 MILP
  CEGIS 闭环及全部 CLI 路径冲突回归；
- 修正 Phase 2 设计中错误的 order-2 blocker 描述：正确回归是在唯一
  约化三阶方上阻断其三个横截线位置；设计也明确两线强化从当前接受状态
  启动；
- README 复现命令改为写入全新临时目录，避免触碰冻结产物。

历史实验文件保持逐字节不变，其内嵌 provenance 仍记录运行当时的源码
哈希；重建后的 manifest 同时记录这些不可变产物和审查加固后的当前源码。
这种源码哈希差异来自上述非算法性事后加固，不被描述为原实验的逐字节
重演。当前全量回归为 `145 passed in 17.58s`。

## 2026-07-31：Phase 3 Task 4 — order-11 batched all-position MILP-CEGIS

输入 `artifacts/best_order11.txt` 在求解前重新通过 Latin 检查；聚合 DP 与具体
位置枚举均为 `778`（唯一、字典序稳定），cell-SAT 为 `SAT`，见证列
`[9,7,10,1,6,2,0,4,3,5,8]`。字面输入 SHA-256 为
`eaa74c077cc87e2fb19f2fbbc00df4a75d220225e3e7a4e151779b814a2531af`；规范化
SHA-256 为要求的
`6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c`。

Smoke 命令：

```text
/opt/anaconda3/bin/python batch_milp_cegis.py --initial-blocker-square artifacts/best_order11.txt --expected-initial-count 778 --batch-size 128 --max-blockers 1500 --max-iterations 10 --selection-seed 2026073101 --objective-seed 2026073102 --time-limit 60 --node-limit 100000 --mip-rel-gap 0 --output artifacts/phase3_batch_cegis_smoke.json --best-square artifacts/phase3_batch_cegis_smoke_best.txt
```

状态 `BLOCKER_LIMIT`，6 轮、1,500 blockers、`41.224821 s`，有效 incumbent
存在，故没有 retry。逐轮 exact 计数：`3446, 3504, 3499, 3427, 3519, 3581`；
最佳 `3427`，SHA-256
`bc4ff2b9a809bc4f5decd2aecd5aaa409797006f16435fc90f22f57bec5ed5e4`。

Formal 命令：

```text
/opt/anaconda3/bin/python batch_milp_cegis.py --initial-blocker-square artifacts/best_order11.txt --expected-initial-count 778 --batch-size 512 --max-blockers 5000 --max-iterations 12 --selection-seed 2026073111 --objective-seed 2026073112 --time-limit 300 --node-limit 1000000 --mip-rel-gap 0 --output artifacts/phase3_batch_cegis_order11.json --best-square artifacts/phase3_batch_cegis_order11_best.txt
```

状态 `BLOCKER_LIMIT`，9 轮、5,000 blockers、`307.163435 s`；逐轮 exact 计数：
`3446, 3531, 3660, 3504, 3580, 3437, 3435, 3536, 3411`；最佳 `3411`，
SHA-256 `c910c44ec7fbe07bea6a418f18bd636f0394efb0f6a8d845cf689a3bf64668bd`。
fresh 检查为 Latin、DP=枚举=`3411`、cell-SAT=`SAT`，见证列
`[9,8,6,4,3,1,0,5,7,2,10]`。controller audit 还独立核验了 formal best 的
Latin reduced、DP=3411、枚举3411 unique、SAT witness 有效，以及 9 轮标量
history invariant。

两份 JSON 的独立检查均通过：每轮 `before + added = after`、
`fresh - added = deferred`、记录 DP=枚举、旧 blocker overlap=0、全部 master
为 feasibility、最终 blocker 唯一且长度匹配历史。所有 master status 均为
`OPTIMAL`（1 node）；`BLOCKER_LIMIT` 是预算停止而非数学证明。未出现零候选，
故未启动 README 的 CNF/DRAT certificate gate。

环境：CPython `3.13.9`、NumPy `2.1.3`、SciPy `1.15.3`、bundled HiGHS。
产物 SHA-256：smoke JSON
`7c77b4dc5dcc9325672b8215357a9d0441e9d1203ba793fcb46f235a11823942`；smoke best
`bc4ff2b9a809bc4f5decd2aecd5aaa409797006f16435fc90f22f57bec5ed5e4`；formal JSON
`625957216f6842fa1ecc83e95404bf0b7c2e9576bc8459805fc40ff7e676da8e`；formal best
`c910c44ec7fbe07bea6a418f18bd636f0394efb0f6a8d845cf689a3bf64668bd`。

两份 JSON 的 `provenance.sources` 逐项相等，完整 8 项源码 SHA-256 为：
`batch_milp_cegis.py`
`984593d7d13551c11541d59bf876f191fb1701c427d0805afe41e851fe7eb923`；
`drat_rup_checker.py`
`9e1160a9df297ec58b1ea8a7a67ecab0e837ae6c4d97cd4da85bfc501dac1f7f`；
`latin_generators.py`
`2802c5293af416f1969a9c8840e140b874b06dedfe46ec0bce05e0a9b1228748`；
`latin_verifier.py`
`2d6a9ea47d92eff7befba227acb16dfb9a51beaa0f960130314f75d86fe5ab27`；
`milp_cegis.py`
`1903fc8dc5ce21308fb3cd4422b57e26d97bdf67ba8eabdf138cba92813b0c1e`；
`provenance.py`
`cb63f68698edfc6381a8a12bec4040affcacdf91999be32a0222db7020e4fbca`；
`transversal_counter.py`
`31ac6fd9c207f1686a912293a78dc791b555bdf701c402ab9e29019f7c9d01ad`；
`transversal_sat.py`
`86de9e9ae00565fc6934af66575b377d242e94f22776dcd83cd9a470126271ac`。

这只是固定种子的有限 CEGIS 搜索；浮点 MILP backend 的 optimal/limit/infeasible
状态都不构成 Ryser 猜想的证明。该实验没有改善冻结 `778`，也没有找到反例。

## 2026-07-31：Phase 3 Task 7 — 11 阶 improper-walk 实验

本节由独立证据审计直接从 7 对 JSON/TXT 与完整 history 重算，不采用运行代理
摘要作为验证依据。严格 JSON 解析同时拒绝重复 key、NaN 与 Infinity；14,200
条记录逐条通过 cache/duplicate、summary、accepted/current、best/improvement、
FIFO tabu、aspiration、temperature 与 stop 算术核验。全部 14,200 个 proposal
均 proper return，excursion limit 和零计数均为 0；所有报告的
`is_mathematical_certificate` 均为 `false`。

### Exact commands、冻结参数与环境

```text
/opt/anaconda3/bin/python '/Users/zhangchiguyue/Documents/Codes/Ryser 奇阶拉丁方横截线猜想/improper_search.py' --input artifacts/best_order11.txt --seed 2026073130 --proposals 200 --max-excursion 200 --temperature 2000 --cooling 0.9995 --tabu-tenure 256 --output artifacts/phase3_improper_smoke.json --best-square artifacts/phase3_improper_smoke_best.txt
/opt/anaconda3/bin/python '/Users/zhangchiguyue/Documents/Codes/Ryser 奇阶拉丁方横截线猜想/improper_search.py' --input artifacts/best_order11.txt --seed 2026073141 --proposals 3000 --max-excursion 200 --temperature 2000 --cooling 0.9995 --tabu-tenure 256 --output artifacts/phase3_improper_order11_run1.json --best-square artifacts/phase3_improper_order11_run1_best.txt
/opt/anaconda3/bin/python '/Users/zhangchiguyue/Documents/Codes/Ryser 奇阶拉丁方横截线猜想/improper_search.py' --input artifacts/best_order11.txt --seed 2026073142 --proposals 3000 --max-excursion 200 --temperature 2000 --cooling 0.9995 --tabu-tenure 256 --output artifacts/phase3_improper_order11_run2.json --best-square artifacts/phase3_improper_order11_run2_best.txt
/opt/anaconda3/bin/python '/Users/zhangchiguyue/Documents/Codes/Ryser 奇阶拉丁方横截线猜想/improper_search.py' --input artifacts/best_order11.txt --seed 2026073143 --proposals 3000 --max-excursion 200 --temperature 2000 --cooling 0.9995 --tabu-tenure 256 --output artifacts/phase3_improper_order11_run3.json --best-square artifacts/phase3_improper_order11_run3_best.txt
/opt/anaconda3/bin/python '/Users/zhangchiguyue/Documents/Codes/Ryser 奇阶拉丁方横截线猜想/improper_search.py' --input artifacts/best_order11.txt --seed 2026073144 --proposals 3000 --max-excursion 200 --temperature 2000 --cooling 0.9995 --tabu-tenure 256 --output artifacts/phase3_improper_order11_run4.json --best-square artifacts/phase3_improper_order11_run4_best.txt
/opt/anaconda3/bin/python '/Users/zhangchiguyue/Documents/Codes/Ryser 奇阶拉丁方横截线猜想/improper_search.py' --input /tmp/ryser_phase3_cyclic_order11.txt --seed 2026073151 --proposals 1000 --max-excursion 200 --temperature 2000 --cooling 0.9995 --tabu-tenure 256 --output artifacts/phase3_improper_cyclic_order11.json --best-square artifacts/phase3_improper_cyclic_order11_best.txt
/opt/anaconda3/bin/python '/Users/zhangchiguyue/Documents/Codes/Ryser 奇阶拉丁方横截线猜想/improper_search.py' --input artifacts/random_baseline_min_order11.txt --seed 2026073152 --proposals 1000 --max-excursion 200 --temperature 2000 --cooling 0.9995 --tabu-tenure 256 --output artifacts/phase3_improper_random_order11.json --best-square artifacts/phase3_improper_random_order11_best.txt
```

Smoke 有完整 200 条 history、145 个非起点不同 digest、145 次 fresh exact、
55 次 duplicate、142 次接受且 excursion-limit rate 为 0%，故通过 gate；formal
参数冻结为 `3000/200/2000/0.9995/256`，未按结果调参。

环境为 `/opt/anaconda3/bin/python`、CPython `3.13.9`、Clang `20.1.8 `、
`macOS-27.0-arm64-arm-64bit-Mach-O`。本搜索链只使用 Python 标准库与仓库本地
模块，无第三方数值或 SAT 依赖。7 份 provenance 的 6 项源码哈希均与当前字节
一致：

- `improper_search.py`
  `d37fea953ed5ef88f7510077ce945df1a39df6ed672b5c4c9db21390e38cc541`；
- `improper_latin.py`
  `8e6424dc04aef04121e7bf8999f17214c8b937c8f5869b31e32c6dc9894a14d4`；
- `latin_generators.py`
  `2802c5293af416f1969a9c8840e140b874b06dedfe46ec0bce05e0a9b1228748`；
- `latin_verifier.py`
  `2d6a9ea47d92eff7befba227acb16dfb9a51beaa0f960130314f75d86fe5ab27`；
- `transversal_counter.py`
  `31ac6fd9c207f1686a912293a78dc791b555bdf701c402ab9e29019f7c9d01ad`；
- `provenance.py`
  `cb63f68698edfc6381a8a12bec4040affcacdf91999be32a0222db7020e4fbca`。

### 起点与 fresh 数学核验

- `artifacts/best_order11.txt`：字节 SHA
  `eaa74c077cc87e2fb19f2fbbc00df4a75d220225e3e7a4e151779b814a2531af`，
  规范 SHA `6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c`；
  Latin/reduced，DP=具体枚举=778（unique/sorted），SAT 见证
  `[9,7,10,1,6,2,0,4,3,5,8]`。
- 循环起点命令字面路径 `/tmp/ryser_phase3_cyclic_order11.txt`，provenance
  解析路径 `/private/tmp/ryser_phase3_cyclic_order11.txt`。2026-08-04 复审时发现
  临时文件缺失，同日依照已知约化 11 阶循环方并用 canonical formatter 恢复；
  现已验证存在，字节/规范 SHA 均为
  `c3a7b3cc896a679e6b716767eb44df681ff88c0db1dbd2124c5bca091e9ca3ee`；
  Latin/reduced，DP=具体枚举=37,851（unique/sorted），SAT 见证有效。此恢复记录
  不声称该临时文件从 producer 运行至今持续存在。
- `artifacts/random_baseline_min_order11.txt`：字节 SHA
  `ffcc0edea374cf8fa9f97a880889782a001e94e4945a4b8384bc334349fb7ec8`
  （与冻结 manifest 一致），规范 SHA
  `12e16ccbf4be44bca7ac68bf676d5f3da7452805d1c5906e95242681f35210d7`
  （与 baseline 最低样本一致）；Latin/reduced，DP=具体枚举=3,352
  （unique/sorted），SAT 见证有效。

逐个 fresh 检查了三个输入和全部 embedded best/final/improvement，共 26 个
对象、19 个不同约化拉丁方；所有 DP 都等于具体枚举，枚举 unique/sorted，
cell-SAT 都返回枚举内的有效见证。7 个 best TXT 均逐字节等于 embedded best。

### 运行结果与诊断

| run | seed | fresh unique | duplicate | accepted | improve | 起点→最佳→终值 | elapsed |
|---|---:|---:|---:|---:|---:|---:|---:|
| smoke | 2026073130 | 145 | 55 | 142 | 0 | 778→778→3589 | 17.9 s |
| run1 | 2026073141 | 2354 | 646 | 2253 | 0 | 778→778→3458 | 389.573 s |
| run2 | 2026073142 | 2377 | 623 | 2290 | 0 | 778→778→3379 | 约 383 s |
| run3 | 2026073143 | 2365 | 635 | 2279 | 0 | 778→778→3417 | 约 356 s |
| run4 | 2026073144 | 2358 | 642 | 2275 | 0 | 778→778→3430 | controller wall 约 350 s |
| cyclic | 2026073151 | 809 | 191 | 791 | 6 | 37851→3324→3527 | 124.28 s |
| random | 2026073152 | 799 | 201 | 789 | 3 | 3352→3291→3539 | 112.03 s |

JSON 没有 elapsed 字段：389.573 s 是记录的 command elapsed；smoke/cyclic/
random 是 producer/controller command wall；run2/run3 是 controller 完成观察
的取整约值；run4 是 controller wall 的取整约值，均不冒充内嵌计时。

六条正式/多样性链的 proper-return steps（min/median/mean/max）分别为：
run1 `1/6/11.061667/83`，run2 `1/6/10.885667/108`，run3
`1/6/10.615000/83`，run4 `1/7/11.029667/117`，cyclic
`1/7/11.186000/99`，random `1/6.5/10.885000/91`。

对应 duplicate/limit/accept/improve rates（以 completed 为分母）为：
run1 `21.5333%/0%/75.1000%/0%`，run2
`20.7667%/0%/76.3333%/0%`，run3
`21.1667%/0%/75.9667%/0%`，run4
`21.4000%/0%/75.8333%/0%`，cyclic
`19.1000%/0%/79.1000%/0.6000%`，random
`20.1000%/0%/78.9000%/0.3000%`。

候选 T（min/median/mean/max）、lag-1、lag-10 Pearson、候选 digest 不同数：

- run1：`778/3494/3491.205667/3725`，`0.529365`，`0.012217`，2355；
- run2：`2715/3490/3489.984333/3676`，`0.328634`，`0.022385`，2377；
- run3：`2990/3490/3490.079333/3687`，`0.387234`，`-0.022510`，2365；
- run4：`3294/3495/3493.832333/3731`，`0.353434`，`-0.002316`，2358；
- cyclic：`3324/3493/3492.331000/3673`，`0.349956`，`0.048272`，809；
- random：`3291/3491.5/3490.869000/3706`，`0.325526`，`-0.009564`，799。

四 formal 的 `unique_exact_evaluations` 总和严格为 **9,454**，每条均不少于
2,000，因此无需 `_extended`。四条 attempted candidate digest 并集为
**9,455**：多出的 1 是 run1 proposal 3 唯一一次尝试起点 digest（duplicate、
tabu、rejected，T=778）。run1 排除该起点后的新候选最低为 1,880；其余三条
候选最低为 2,715、2,990、3,294。四条链六个两两 attempted-digest overlap
均为 0；移除起点后的新 digest 两两 overlap 也均为 0。这里是 digest 并集，
不是 formal unique 字段总和，也不声称 isotopy/paratopy 类别覆盖、均匀采样
或快速混合。

### 产物字节 SHA-256

| pair | JSON | best TXT |
|---|:---|:---|
| smoke | `512ff3bcb329325eb88a4ccf788bed0f53e8be5bdb93a117cad9e9a4f7fc9979` | `6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c` |
| run1 | `c6a9e8fda9180ea3b560472d56c2fef95cbf6b3005d508f87295a8566967f4bd` | `6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c` |
| run2 | `7ab98905160dac65a78035d1107a9e158db7ec2cc37b3a1712a49c7f5d8c999e` | `6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c` |
| run3 | `17661ac4109b3afd49622868246735e658da1e1d42a352d39ba334a84704d450` | `6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c` |
| run4 | `9eeed746db6381b8bce5acba04be71eee885aa231ba628b2ceba1c94ff2bea13` | `6dfd528f98df4a47fbe9fc9c6eba1e96f976116204e0474a55b4590346c08c6c` |
| cyclic | `8df8db5dd976dda3004cd445935a97bbe43f8f0bc7df3557ec299ee0bc042c85` | `c5d971db656b7667e739d0a07ea03910ace61e417fe2efa1408f6991ec74776b` |
| random | `04002ec84a7919805636b672e4d9dedf4d80905524ada698f8acb4e76bf28c39` | `f6f0af66718ce74643cbb17603a18720689bb82648f036a8aa338ba5ecbb1fef` |

所有 formal 新候选都未低于 778；cyclic/random 的降低说明轨迹能改善这两个
高计数起点，但不改善冻结纪录。全局 fresh verified minimum 仍为 **778**。
这是有限固定种子搜索，不是穷举；正计数与 SAT 见证表明没有反例，却不证明
778 全局最小。没有零候选，故未触发 CNF/外部 DRAT/LRAT certificate gate。
history 未存 annealing uniform draw 或所有候选方阵，因此非 tabu 的 uphill
随机接受位不能只从 artifact 重算；其余证据允许的 cache、current、best、
tabu、aspiration、forced acceptance 与 stop 转移均已逐项核验。

### 2026-08-04：文档证据修复（post-hoc，不回填历史）

现存 7 份 producer provenance 保存了搜索命令、冻结输入/参数和六项 producer
源码哈希；本节原有内容也保存了数学审计结论。但现存文件没有保存 Task 7 要求的
三条 fresh preflight（两项 improper focused tests、完整 pytest、compileall）在
搜索前执行的命令输出、时间或退出状态，亦没有独立审计的精确命令。Task 6 的较早
测试记录不能证明 Task 7 搜索前重新执行过它们。因此这三项 preflight 和独立审计
命令均为 **pre-search evidence gap**；不得将下列 2026-08-04 运行倒填为
2026-07-31 搜索前的 gate。

2026-08-04 在仓库根目录运行：

```text
python -m pytest -q tests/test_improper_latin.py tests/test_improper_search.py
# exit 0: 137 passed in 5.80s

python -m pytest -q -p no:cacheprovider
# 第一次并发工作区运行 exit 1；同日 -x 观察为 401 passed, 1 failed in 24.10s：
# tests/test_sat_master.py::test_cnf_rejects_forged_base_clause_stream[missing]
# 当时输出同时显示 ValueError 文本 “base_clauses is outside the clause sequence”
# 与 regex 期望 “clause count|deterministic clause stream”；这只是观察，不证明根因。

python -m pytest -q -p no:cacheprovider
# controller 报告稳定树后 fresh 重跑，exit 0: 477 passed in 26.10s
# 共享树并发增加测试后的最终复核也 exit 0: 484 passed in 28.49s

python -m compileall -q improper_latin.py improper_search.py
# exit 0，无诊断输出

PYTHONPATH=. python /tmp/phase3_task7_posthoc_audit.py
# PASS: 7 strict JSON/TXT pairs; 14200 history entries; 10 independently
# DP/enumeration/SAT-validated stored best/final squares
```

最后一条是此次补记的精确独立 post-hoc audit command。`/tmp` 脚本严格解析
JSON（拒绝重复 key 和非有限数），核验 7 对 JSON/TXT、seed/request/history
长度/索引/终态、best TXT/规范 digest，并对每份存储 best/final 独立执行
Latin/reduced、DP、sorted/unique 具体枚举和 cell-SAT witness 检查。其范围较原
历史的完整逐 history 语义审计窄，不能冒充历史运行记录。第一次失败保留为真实的
并发工作区观察，但不据此断言根因；稳定树的 fresh full
pytest 为 477 passed，随后共享树增加测试后的最终复核为 484 passed。两次通过
均是 post-hoc 观察，仍不能补证 2026-07-31 搜索前执行过 required
fresh preflight。此文档任务未改动源码或测试。

补齐的 validator 当前 SHA-256（**仅** 2026-08-04 post-hoc audit trust boundary，
不是 producer 运行时 frozen hash）为：`transversal_sat.py`
`86de9e9ae00565fc6934af66575b377d242e94f22776dcd83cd9a470126271ac`；
`drat_rup_checker.py`
`9e1160a9df297ec58b1ea8a7a67ecab0e837ae6c4d97cd4da85bfc501dac1f7f`。

恢复循环输入后再次运行：

```text
PYTHONPATH=. python /tmp/phase3_task7_posthoc_audit.py
# PASS: 7 strict JSON/TXT pairs; 14200 history entries; 10 independently
# DP/enumeration/SAT-validated stored best/final squares
```

## 2026-08-04：Phase 4 SAT master 与确定性 SAT-CEGIS 阶梯

Phase 4 Task 1–2 完成了约化 11 阶拉丁方的确定性 PicoSAT master 和证据安全的
batched CEGIS CLI。最终 fresh gate 为：Task 1/2 focused `228 passed`，全套
`596 passed in 21.84s`，`py_compile` exit 0；Task 1 与 Task 2 均经独立 spec/
code-quality 终审为 CLEAN。PicoSAT 的 `UNSAT`/`UNKNOWN` 均被编码为非数学证书。

起点始终为 `artifacts/best_order11.txt`，字节 SHA-256
`eaa74c077cc87e2fb19f2fbbc00df4a75d220225e3e7a4e151779b814a2531af`，
独立 DP=具体枚举=778。三条 producer 固定 CPython `3.13.9`、pycosat
`0.6.6`、`PYTHONHASHSEED=0`、`TZ=UTC` 和预先冻结的 propagation limit
`200000000`：

| run | seed / batch / cap / iterations | status | SAT 候选 | final blockers | run-best T | elapsed |
|---|---|---|---:|---:|---:|---:|
| smoke | `2026080101 / 512 / 5000 / 5` | `ITERATION_LIMIT` | 5 | 3338 | 3394 | 3.722476 s |
| 20k | `2026080111 / 2048 / 20000 / 12` | `BACKEND_UNKNOWN` | 9 | 19210 | 3414 | 72.793995 s |
| 50k | `2026080121 / 4096 / 50000 / 16` | `BACKEND_UNKNOWN` | 13 | 46016 | 3352 | 166.176499 s |

50k 是条件升级：20k 在 9 个连续可验证 SAT 候选后才首次 UNKNOWN，且只构建
容量基准显示内存有界。实际 build-only 结果为：778 blockers
`9889 vars / 123823 clauses / 343474 literals / 62,242,816 B peak RSS`；5k
`56331 / 685349 / 1968944 / 256,016,384 B`；20k
`221331 / 2680349 / 7743944 / 960,086,016 B`；50k
`551331 / 6670349 / 19293944 / 2,333,016,064 B`。对应精确 canonical DIMACS
总字节为 `2,000,670 / 11,963,161 / 48,940,479 / 124,021,407`。

三对产物均由独立只读脚本重新解析并执行 Latin/reduced、aggregate DP、具体
枚举 unique/sorted、cell-SAT witness、blocker/history 算术以及冻结 source/input
哈希核验，全部 PASS。SHA-256：

| pair | JSON | best TXT |
|---|---|---|
| smoke | `a503782de3be8019f5c6974332940a602451769f3cbdbed16a941765f0eda928` | `b07fddc9bd7ebbfb9e04ff9c9d9487a43ae0ff37638fd680f31cca2c6b42fe9e` |
| 20k | `37b70fc12b628458c8bdff664b33f922fa70791c1a70d8759d4a098378c47c15` | `4ec45344b19881b8bfefbcb758c7629063ecdb8da3dc588f825ca74500ca5de1` |
| 50k | `0c670b7f290dca67b3e15a466cb0ce6b31f48e1136bd67de24a11a0e33b3988f` | `87af463aec487c63d6239cbc8a63a3160765f20522999df2163da79db5c372c2` |

run-best 的独立 DP=枚举分别为 3394、3414、3352，且都存在有效 cell-SAT
见证；因此它们明确不是反例。全局最小仍为 **778**。本轮没有零候选，未触发
外部 DRAT→LRAT 证书门；完整命令、逐轮变量/子句/计数和审计边界见
`.superpowers/sdd/phase4-task-3-report.md`。

## 2026-08-04：Phase 4 外部 DRAT→LRAT→CakeML 证明门

从三个官方仓库固定并本机构建：Kissat `rel-4.0.4` / full commit
`8af8e56f174b778aef3aa45af9f739b2a5f492c2`，drat-trim commit
`2e3b2dc0ecf938addbd779d42877b6ed69d9a985`，cake_lpr commit
`a36874a8b750b43fe4b385b8ddbf5b033e46a3fa`。归档/编译器/flags/license/
binary/help 哈希均冻结在 `toolchain/toolchain_manifest.json`（SHA-256
`27144fe3be0b4fedfd3cfbb75c11ae89ec6e9e5a27fed9af00fee2a828da5bed`）。
Kissat 上游测试 `869/869` 通过；二进制 SHA 分别为 Kissat
`23f330ac681c73b889e4f8831d90b426645a87b50df9df60f739b0eeda96e55d`、
drat-trim `90004dd96b5105fcf8a90a607b15ef6e5e304d54405d7a94e4f18595653d7983`、
cake_lpr `e645272abd0144f62e03dbb3145c44751d44a64c13057d692f88cfca3caae0ad`。

`external_sat_backend.py` 以 canonical DIMACS 冻结并重解析完整 Task-1 CNF；
校验工具/producer source 哈希；SAT 必须给出覆盖全部变量且逐子句满足的模型；
UNSAT 必须依次满足 Kissat exit20+ASCII DRAT、drat-trim exit0/VERIFIED+LRAT、
cake_lpr exit0/精确 `s VERIFIED UNSAT`/空 stderr。已存在目录不覆盖，timeout、
hash mismatch、非 canonical CNF、无效模型和未检查 UNSAT 都保持非证明。

TDD 中，第一组工作区内 certificate 暴露了 UTF-8 路径 bug：Kissat 注释回显中文
路径，而初版错误地把整段 stdout 当 ASCII。原失败产物保持
`BACKEND_INVALID`/`UNSAT_UNCHECKED`；修复仅将输出容器按严格 UTF-8 解码，状态/
model token 仍严格。最终含中文路径 SAT/UNSAT 回归通过。Task focused
`16 passed`，全套 `612 passed in 22.13s`，compile exit0。

权威小阶证书：

- order-3 SAT base：CNF SHA
  `77f40c4a404feaa40cbaeff7127aff6b02a5530cde353bf753a217e92d8e7e14`，
  模型逐子句通过；manifest SHA
  `b695f1a2419575bad471f5bfb27f5bbcb05544ed154da77c7f9e727fc52dbd60`。
- order-3 三 blocker master UNSAT：CNF/DRAT/LRAT SHA 分别为
  `ecb0c5ab19fe731b31021b385c15346a65b67eb480ba311ba425b584fe5d8023`、
  `2758daa506f7ec17750013fe3f4de311724b9d45538362cf3b909eb24020de19`、
  `f8abd5d36e25ed5faaacf012ce8a22bdaf70d2b958a10cfcbf9c9207c9b856b9`；
  三段 gate 全过，第二次独立重生成 LRAT 字节相同；manifest SHA
  `bd3deeea95bec27e241edcca579f3bf7da81d2d1977120c3085fb76ecfa67b97`。
- 强负测试使用 order-5 全 120 position master（725 vars/4554 clauses）；有效
  DRAT/LRAT 均通过，manifest SHA
  `d7b4fccaa26fe8af0c76a64f775941076e17fa7ff178f1b397c07e0eb5f9c3f9`。
  把核心行 `390 85 0` 单字节改为 `390 89 0` 后，drat-trim exit1 且
  `s NOT VERIFIED`，未运行 cake_lpr，所有证书 flag 为 false；拒绝记录 SHA
  `4b5ea090dfb127b09f566fc8b03f19e49658555a8e5712e7d2ce9c9868da2a5a`。

这里的 `fixed_cnf_unsat_certified=true` 只证明相应小型冻结 CNF UNSAT；
`backend_unsat_is_mathematical_certificate=false` 且
`is_ryser_counterexample_certificate=false`。当前仍无 11 阶零候选，全局记录仍
为 DP=枚举=**778**，所以此阶段完成的是证书基础设施，不是 Ryser 反例。
完整审计见 `.superpowers/sdd/phase4-task-4-report.md`。

## 2026-08-04—2026-08-10：Phase 5 近邻攻击与 Hamming-SAT 局部定理

### Hybrid Latin trades 与目标 MILP

`latin_trade_search.py` 加入了两符号 Kempe cycle trades，并与原有行/列
cycle trades 组成保持 Latin 性的 hybrid 邻域。从冻结记录 (T=778)
出发运行 4 条链，seed 为 `2026080411`–`2026080414`；每条 150
steps、每 step 精确评估 10 个候选，合计 6,000 次精确评估。
四条链的 best 均为 778，final 分别为 778、824、836、784；新出现
的 778 方阵已精确确认为原记录的转置，不是新的副同位类。

`milp_cegis.py` 的 target-objective 模式以 778 条目标横截线为 blocker，
用 HiGHS 直接最大化与目标方阵的一致格数。多组 120 s / 1,000,000
node 尝试中，最接近的已审计可行解为 agreement 101（恰改 20 格），
DP=具体枚举=3,043，cell-SAT 亦给出有效横截线见证。以该解的
3,043 条横截线作为新 blockers 的第二步在 120 s 内无 incumbent。
这些都是有限搜索失败，不是不可满证明；全局记录未改善。

### 确定性 Hamming-SAT 编码和独立审计

`hamming_sat_search.py` 构建如下冻结 CNF：约化 Latin master；目标
方阵全部 778 条横截线的位置 blockers；以 Sinz sequential counter
约束 100 个内部格中至多 (k) 格不同；以 full-interior no-good
排除已见方阵。目标 DP 与具体枚举必须相等才能构建；SAT model
必须完整赋值所有变量、逐子句重放成功，再解码。解码候选还会独立
执行 Latin/reduced、Hamming 距离、旧 blocker overlap、DP、具体枚举和
cell-SAT 一致性审计。

`external_sat_backend.py` 新增的 generic canonical-CNF 入口不放宽 Phase 4
门槛：SAT 只在完整模型逐子句验证后接受；UNSAT 只在 Kissat
DRAT→drat-trim LRAT→CakeML `cake_lpr` 三段均过后标记为 formally
verified。Hamming-ball claim 在 manifest 中与 Ryser 全局 claim 严格分离，
`is_ryser_counterexample_certificate` 始终为 false。focused Hamming/external
回归当时为 `38 passed in 0.43s`。

### 半径 17、16 的 SAT 解

| radius | exclusions | status | changes | agreement | DP=enum | square SHA-256 | solver |
|---:|---:|---|---:|---:|---:|:---|---:|
| 17 | 0 | SAT_VALIDATED | 17 | 104 | 2,608 | `d26b4dd5f9976852e6f09b209899bcf9ade285bdb05c836343b465eb3cc8309a` | 24.978 s |
| 16 | 0 | SAT_VALIDATED | 16 | 105 | 2,437 | `7219e3708053736f8e075f77d4787f9471a11d9757dc6e4a0df321d5a07e6cce` | 130.785 s |
| 16 | 1 | SAT_VALIDATED | 16 | 105 | 2,437 | `4f80519e95199d19e66319b3a73abc6101fd91f84c69a25f64c8b2626d6b395b` | 542.365 s |

前两份主报告 SHA-256 分别为
`8ed6c0d25ef74e12acea2e210dc6aed94313aa9df07a9649fe00a32e79b3b0c3`、
`80c48c471c29463485eea10a81b403925bfe1274d45e22179614e34c6d37f99c`；
第二个 radius-16 报告为
`9fde26ddd1ded6f5bc380b2059c9654d819ecd65f4b9c0b2b2e738d8c826f8a5`。
对应 CNF SHA 为 `c52150e164034397c4cbb6997e2e506383f7ce3fcc52af47d83497279f4a1258`、
`5a1f4c2f473e9e5c2c786bc4ba361a8eb29679987cd1a61cf19d08b56bb508e8`、
`e4b67ec3a833b75f8dca3d786c142099687cbfdc5e9cf72af436e388e4890ef4`。

后两个 radius-16 方阵不同，但精确三部关联结构检验给出了副同位
见证：坐标置换为 `(1,2,0)`，行置换
`(0,1,2,3,4,6,5,7,9,8,10)`，列和符号置换均为
`(0,1,2,10,7,9,8,4,5,6,3)`。该变换同时固定目标 (T=778)。
独立 `latin_isotopy.py` 将 cycle-conjugacy 搜索和 cell-by-cell witness replay
固化；目标的完整自副同位群恰有 3 个元素，该 radius-16 解的
环境副同位轨道也恰有 3 个成员。但第三个群像（SHA
`39d6fbbe60bf509e8b417a40aa4740200a4b25de82ff2cd3256dfa9360c17689`）
虽为 16 改动、DP=enum=2,437 的 Latin 方阵，却与目标的 blocker
位置有 43 条 overlap，已保存为
`artifacts/phase5_hamming_k16_orbit2_rejected.txt` 但明确不得作为 exclusion。
根因是 blocker 比较固定 `(row,column)` 位置：当副同位把 symbol
坐标混入 row/column 时，它不保持两个不同方阵之间的相对位置
横截线关系。上表两个 SAT 解确属同一副同位类，但不能由此
把整个三元轨道都加入 no-good。

### 半径 15 的形式化局部不可满证明

radius 15 CNF 含 11,374 variables、126,863 clauses、350,926 literal
occurrences，CNF SHA-256 为
`c9c0799871c617efadf9fca90a9f7b03aa6766b60030aef3014297efa8b59a21`。
Kissat 在 302.314 s 后 exit 20；698,186,663-byte DRAT（SHA
`91fbf6fe052f987b7b7037adc7a86b8a88f05e4d77ae98f94ec32a32e5d030a3`）
经 drat-trim 505.537 s 生成 1,703,331,843-byte LRAT（SHA
`e963d715d7d865dd7a14ec7a94de0ceb02df50f3a2fd409ed929e0826f8ca809`）；
CakeML checker 在 35.733 s 后 exit 0，stdout 精确为 `s VERIFIED UNSAT\n`。
报告/manifest SHA 分别为
`26b843f23aca4d4a2ee7d270b02c3de04e12e0d1474f750a41d61beef1b4003d`、
`505bf66bdbe8778d2880acb9e401afad53d846474b773b1a3b8a1d0ca3621c84`。

因而已严格证明的结论是：**在固定目标 `best_order11` 周围，任何同时
阻断目标原有 778 条横截线的约化 Latin 方阵，内部格 Hamming 距离
至少是 16**。radius 16 有 SAT 解，所以这个最小距离正好是 16。
这只是一个局部定理，不证明 (T\ge778)，更不证明 Ryser 猜想或其否定。
目前所有新候选的精确计数仍为正，全局 fresh verified minimum 仍为
**778**；没有零候选，所以不存在 11 阶 Ryser 反例证书。

### 半径 16 解集的完整局部分类

在排除上表两个 radius-16 SAT 方阵后，新 CNF 含 11,473 variables、
127,061 clauses、351,616 literal occurrences，SHA-256 为
`160392e815efe02a2ffa96c48c11728f974fd6faf47842d9b2d991251d4b2947`。
无证明探索运行在 836.288 s 后 exit 20，只记为 `UNSAT_UNCHECKED`；报告/
manifest SHA 为
`459f9e2ce1b08c63d8be6c10cb8afeda18a634f4c65957d1fcfa065bf5a6e187`、
`e3952756ff670c9fa032ed0677af2c14551de75c44f9543001f824f9b1583bf2`。

对同一 CNF 的正式重跑中，Kissat 963.827 s 后 exit 20；2,174,157,194-byte
DRAT（SHA `7c9f5513ce18d9337659cd5e9e2917612578a55dd98764fd50cd99d99cf6e79f`）
经 drat-trim 1,478.124 s 后 exit 0，stdout 含精确 status `s VERIFIED`；
生成 4,936,703,257-byte LRAT（SHA
`2067bed0c765ddbe21cd30e2aad747f8f5556bf1d6b677deff0200430eb657f9`）。
初次 CakeML 以 512 MB heap 运行 128.924 s 后 exit 1，stderr 精确为
`CakeML heap space exhausted.\n`，因此原报告保持 `UNSAT_UNCHECKED`（报告/
manifest SHA 为
`f8d0b752df805bd48b77f52834a8f12550ae4cc8712327b434d56ceb55fcf814`、
`e65e509aec434af4825c44798457db8e26ec167f073b86d27ec70a5c18178a1b`），没有伪报成功。

`verify_existing_lrat_formally` 不复制/改写 CNF 或 LRAT，重新哈希两者、
核验固定 CakeML binary 和 producer sources，只重跑形式 LRAT checker。
8192 MB heap 补充检查在 168.935 s 后 exit 0，stdout 精确为
`s VERIFIED UNSAT\n`，stderr 为空；补充 manifest SHA 为
`0e97d8e3468c416c73a6f99fffa70334a1ddde653d2440b0678f393e9519f11d`。
因此组合证据严格证明：**在该冻结目标周围的内部格 Hamming 半径
至多 16 内，恰有两个约化、能阻断目标全部 778 条原横截线的
标记 Latin 方阵**。两者均恰在距离 16，均为 DP=enum=2,437，且彼此
副同位。这是完整的有限局部分类，不是全局 (T(L)) 下界，也不是
Ryser 证明/反例。

### Hamming 跳跃→盆地下降循环

从首个 radius-16 (T=2437) 方阵出发，hybrid trades、PatternBoost/LNS
和 improper excursions 的完成轨迹为：

| stage | exact work | start→best | best square SHA-256 |
|---|---:|---:|:---|
| hybrid-1 | 3,000 | 2,437→1,569 | `0f872a335f75db599c43746341b0555878b36b323bda1b38f89c4a19afef9adf` |
| hybrid-2 | 6,000 | 1,569→1,541 | `71551707d835a20466e11571c0cd928a5ffcf0505bab0635a6ef1a0125462211` |
| PatternBoost-1 | 500 + 1,600 intensify | 1,541→1,471 | `c736036b351d4da87cbdc1fbea2dd13e0ea5fde69c0d65ae2c771c4a3e64e5f1` |
| PatternBoost-2 | 1,000 + 3,200 intensify | 1,471→1,470 | `a1fe0f20c06d2f25a0705e71aa519bb71a22b047a491e98f77090a0e34297a77` |
| improper | 1,297 unique / 2,000 proposals | 1,470→1,470 | `a1fe0f20c06d2f25a0705e71aa519bb71a22b047a491e98f77090a0e34297a77` |

随后以 (T=1470) 为新目标的 radius-20 Hamming master 在 18 改动处
找到与其旧横截线 overlap=0 的 (T=1606) 新副同位类（报告/方阵 SHA
`c1507cb3867d9a3fc896c82370dba77536490ec5db71a194bd6927d814d4d413`、
`446b94bb0280d9f3ab9005e46b3f715266f31aeef8a672764f427e29753e0d65`）；
4,800 次 hybrid 精确评估后降至 (T=1433)（SHA
`4c728138d05c87b6f046aec6df056d9854b70b46f05ac52fc586f509d07887e9`）。

再以该 1433 方阵为目标，radius-20 在 18 改动处找到 (T=1532)
新类（报告/方阵 SHA
`6fcf49634311d9ff99d8f9a77999ddd25225fb75648709692235e1557e530b06`、
`e17eac0b1d7dc1b9bab3fec49091dd9874073935c7ea4c742a819029bf18ee0d`）；
下降后再得 1433，但精确副同位检验证明它回到前一个 1433 类。
因而该循环将新盆地记录从 1470 改善为 1433，但未超过全局 778。

当前完整回归为 `655 passed, 2 warnings in 29.45s`，`py_compile *.py
tests/*.py` exit 0。所有上述 best/candidate 均另行执行 Latin verifier、
精确 DP 和 cell-SAT；每个计数仍为正，全局 minimum 仍为 **778**。

### 2026-08-10：外部 Kissat 全局 CEGIS 续跑至 101,957 blockers

`external_cegis_step.py` 从任意现有 JSON state 严格读取 order 和无重复
列排列 blockers，构建完整约化 Latin SAT master，用固定 Kissat 执行
一步，并在解码前由 generic backend 重放完整模型的每个子句。候选再
独立执行 Latin/reduced、old-blocker overlap、DP、具体枚举和 cell-SAT，
并将全部新横截线追加为下一 state。order-3 真实两步回归复现了
SAT + 3 blockers 后的探索性 UNSAT。

从 `artifacts/phase4_sat_cegis_50k.json` 的 46,016 blockers 开始，外部
step 14–29 共生成 16 个完整验证 SAT 候选，计数依次为：

```text
3522, 3552, 3566, 3524, 3462, 3402, 3521, 3427,
3489, 3580, 3389, 3515, 3465, 3561, 3469, 3497
```

所有候选的旧 blocker overlap 均为 0，独立 DP=具体枚举，cell-SAT
均给出有效见证。精确 pairwise 副同位检验给出 **16/16 个不同类**，
因而这不是对称副本造成的假多样性。blockers 单调增至 101,957，
但该窗口最低仅为 3,389，未改善 Phase 4 的 3,352，更未改善全局
778。末 state 报告/方阵 SHA 为
`cc2f4fc10363fe79a83b56169c5ba762ec2b78b45cfac10af3f5b9823092a6f7`、
`7a85cfb6217b84e75e883e6574eaeca20023820d2fa9692e163069b78b84ca98`。

同一 101,957-blocker CNF 上，Kissat seed 1 和 2 均返回字节相同的
(T=3493) 方阵（SHA
`e7f940647c96c6e1ac69577fd294bcd89861957d60c03dcaf60fbaa4b84723c8`），
表明单改 seed 在首次随机决策前不改变该模型。以经测试锁定的
`--phase=false --seed=3` 改变了模型，但只得 (T=3507)（方阵 SHA
`31c4f1bd433337680112d099713cdd2b10933de0c66858252eb5c8d980ca0e92`）。
因而外部 solver 解决了先前 PicoSAT propagation-limit 问题，但截至
101,957 blockers 仍未产生低计数候选。所有 UNSAT-free 运行均使用
`--exploratory-no-proof`；本节没有 UNSAT claim，也没有 Ryser certificate。

### 2026-08-15：迁移后审计 radius-17 两条下降轨迹

移动工作目录前启动的两条 500-step hybrid 搜索均已完整写盘，现从
JSON、独立方阵文件和重新执行的验证器审计：

| source | exact evaluations | start→best | best step | accepted | best SHA-256 |
|---|---:|---:|---:|---:|:---|
| radius-17 first class | 6,000 | 2,608→1,501 | 421 | 427 | `1ed7a7da17f30653b6c2ee301bbb1026c92b3e8c3b220a54574c12ee6f857582` |
| radius-17 alternate class | 6,000 | 2,465→1,486 | 264 | 399 | `19f93908d688f94e887ab33df10c8ad122557fb302ccf4cf0d7b9ed556d0aa1c` |

两份 best 均重新通过 `latin_verifier.py`；独立 DP 分别给出 1,501 和
1,486。独立 cell-SAT 分别以列排列
`(9,7,8,3,10,0,2,6,5,4,1)`、
`(9,7,6,5,8,1,4,2,10,3,0)` 找到具体横截线，故两者都明确不是
反例。精确 `find_paratopism` 判定两者彼此不同类，且都不同于已知
T=1,433 盆地和全局 T=778 方阵。全套回归在迁移后的真实目录经兼容
路径运行为 `664 passed, 2 warnings in 27.69s`。本批结果不改善全局
minimum；fresh verified minimum 仍为 **778**。

### 2026-08-15：Phase 6 确定性 exact trade-beam

`latin_trade_beam.py` 将完整 hybrid proper-trade 邻域按层展开：每个新
规范方阵只用两-mask DP 精确评分一次，按 `(T, SHA-256)` 确定性排序，
并保留可重放的 parent trade。4-worker 模式采用无共享状态、无命名
信号量的 Python 子进程分片；这是因为沙箱内 `ProcessPoolExecutor` 在
查询 `SC_SEM_NSEMS_MAX` 时稳定触发 `PermissionError`。单/多 worker
数学结果一致性已有回归覆盖。

首个不做副同位去重的 width-32、depth-2 正式运行：

- layer 1：455 moves、326 unique/fresh，层最低 784；
- layer 2：15,121 moves、9,380 unique、9,289 fresh，层最低 778；
- 合计 9,615 次新精确评分，260.799612 s；没有 `T<778`；
- JSON/best 文件 SHA 分别为
  `95fcf71751d1ff5bf7f04576a19f3ceb7b523851151618a4c1429d306e1870ac`、
  `42ceb8ef4fabd568b955923733734f666d5c1141ad5671f84a70ba5fc23d089c`。

第二层共有 5 个保留的 T=778 标记方阵。精确 `find_paratopism` 对
5 个与原始 Wanless 方阵以及全部两两比较都给出可重放见证，故它们
只是同一副同位类，不是新的已知低值类。

随后在 frontier 选择阶段启用 exact paratopy quotient。只比较相同
精确 T 的候选；起点和此前所有保留 frontier 为类别代表。完整 hybrid
trade 家族在副同位作用下封闭，且 T 为副同位不变量，故这个去重不会
漏掉目标性质或该 move graph 的等价分支。width-32、depth-3 结果：

| depth | moves | unique | fresh | raw layer min | paratopy rejects before fill | retained min |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 455 | 326 | 326 | 784 | 106 | 784 |
| 2 | 14,882 | 9,769 | 9,660 | 778 | 381 | 796 |
| 3 | 15,495 | 10,365 | 9,716 | 784 | 1,031 | 836 |

三层合计 19,702 次新精确评分、19,703 个 exact visited states，耗时
558.182646 s。raw minimum 778/784 均属于被 exact witness 排除的旧类；
不同副同位类 frontier 的第二、三层最低分别为 796、836。JSON/best
文件 SHA 分别为
`5910be4bee43321ba3516140446185ef1cd6db33afc40012ad1adb2acc288d94`、
`003341d724f903a46da0fa22936fa53052f2be009d7320281b3421fe9cfeb9dd`。
best tie 重新通过 Latin、DP=具体枚举=778，cell-SAT 给出列见证
`(9,8,10,0,4,2,1,5,6,3,7)`，并经 exact witness 判定与起点副同位。

因此这两次是严格有限的负搜索结果，仍不证明 778 为下界。没有零
候选，未触发外部 DRAT/LRAT 证书 gate；全局 fresh verified minimum
仍为 **778**。新增功能后的完整回归为
`671 passed, 2 warnings in 29.97s`，`py_compile *.py tests/*.py` exit 0。

#### depth 4 与低壳层局部下降

相同参数扩到 depth 4 时前三层的 moves/unique/fresh/min/frontier
逐字段重现 depth-3 JSON；新增层为 15,599 moves、10,807 unique、
9,903 fresh，raw minimum 784，填满 32 个新副同位类前排除 1,525 个
已有类。保留 frontier 最低为 920；四层合计 29,605 次新 DP、29,606
visited states，耗时 766.927417 s。JSON/best SHA 分别为
`7b159737fe7c9464656679e25c5bef09dc27e197272267ec534a6f2192b99791`、
`003341d724f903a46da0fa22936fa53052f2be009d7320281b3421fe9cfeb9dd`。
仍没有 `T<778`。

提取 depth-4 四个最低 exact-paratopy-distinct frontier（T 为
920、928、928、930）后分别运行 hybrid 下降：

| start | seed | exact evals | best step | best T | best square SHA | paratopy vs Wanless |
|---:|---:|---:|---:|---:|:---|:---|
| 920 | 2026081501 | 6,000 | 9 | 778 | `b711bd0d5e5d718128068ccbc0673fd3ece915f0a5bdd4ead37599de327aa10d` | yes |
| 928 | 2026081502 | 3,600 | 25 | 778 | `0cca00e6345b94d35f4fdd44b750b9cee68ad6c0d713ab13ea5243255ac60fd1` | yes |
| 928 | 2026081503 | 3,600 | 100 | 778 | `e953f4e99003408d4530bc70b79fc8360214999d93f45376ab23a3914c99e2fe` | yes |
| 930 | 2026081504 | 3,600 | 49 | 778 | `4460b5b696c243483ab0a107c9d3cd1a09f1e845d2cdea22734fd09a31936b69` | yes |

四个终点各自通过独立 DP 和 cell-SAT；后三个终点两两也经 exact
paratopy witness 判定为同类。因而这些新类都沿很短的下降路径回到
Wanless T=778 类，未发现第二个低值类，更未发现反例。

#### 全局 external CEGIS steps 30--35

从 101,957 blockers 的 step-29 state 继续六步无证明探索。所有 SAT
模型均经完整逐子句重放；候选均为 Latin/reduced，old-blocker overlap=0，
DP=具体枚举，且 cell-SAT 给出见证：

| step | blockers before→after | candidate T | square SHA-256 | report SHA-256 |
|---:|---:|---:|:---|:---|
| 30 | 101,957→105,450 | 3,493 | `e7f940647c96c6e1ac69577fd294bcd89861957d60c03dcaf60fbaa4b84723c8` | `6d8527cbd98029b407d49606abbaebf68c1613d80c73e193a9dba44db24f1d4e` |
| 31 | 105,450→109,001 | 3,551 | `b6d28dd58c97d3fc2588aeb3e0fac5b9a8c0c74af55ae6b7fd3ad9f5f17afd1b` | `085c5ff80244a8a46c593cc1afa4efee9445fe99e7add958ec7bbfff5c0f5c08` |
| 32 | 109,001→112,472 | 3,471 | `f6ba58d27ba2604526d428818a534d27b8d7387a0aa451be98c20c01ded8dc13` | `72f8bc385048394c49eca3b1612fe210d52830d3f9755732ad580306096ebdd7` |
| 33 | 112,472→115,908 | 3,436 | `09e55f2d1c7f223f2bcff7164f80918ccaebe11a8f674a67d193427e4643df6f` | `06d52fa50d380f0d19efbefc726165d500ebb3adf91b8090915f37bc4f9ad8cb` |
| 34 | 115,908→119,512 | 3,604 | `4b686ff48a83bc47a0f7eaec6ed25ff782b9c908ab77f6d902df0be73f12d420` | `b3b70f68dfef353c4a48094c530a13b37db6e265cb3229ce242d2801fb9c6255` |
| 35 | 119,512→122,965 | 3,453 | `b2cb87a97e238e6784a1d90e07af71c3f4a98f166fedb5d3546f1ba8314b52da` | `4df58809b9753d901911da89d3e80a0b50b310eaa7f4075a51a15be2fd540034` |

六个候选两两为不同副同位类，并且都不同于此前默认 steps 14--29
的 16 个类。step 30 方阵与先前在同一 step-29 state 上做的 seed 1/2
替代求解相同，但其横截线此前未并入主状态；本轮现已正式加入。
blockers 单调增到 122,965，但候选最低仍为 3,436，未改善既有 CEGIS
最低，更未改善 778。本批全为 SAT；不存在 UNSAT claim 或证明证书。

steps 36--40 继续得到五个 `SAT_VALIDATED` 模型：

| step | blockers before→after | candidate T | square SHA-256 | report SHA-256 |
|---:|---:|---:|:---|:---|
| 36 | 122,965→126,496 | 3,531 | `3ee5fb382cf1772511bff5d1f0ae214a06d78a8e4c006f9bb2d8917a183a755f` | `171eb60cd8b9cf6ff072d05a7d92b77477361c7acbf06ee583f96446739c36bd` |
| 37 | 126,496→130,021 | 3,525 | `d35b1a6e48ebc81f999889b40770e94694b9aefb05baaef8c32e377beaa2025f` | `bcffe5ef6666d1ccea796283dd798a600e88560b4dbf03f5f6d3e293eec459ea` |
| 38 | 130,021→133,460 | 3,439 | `48ce3431467623f83dbd894f4fca5556770c01c6702d6f119e378a989d5e8553` | `bf5b2a4a0dd40f9f73321886140ebca9b1162e02fb8c74a8f69e29b06c78f490` |
| 39 | 133,460→136,926 | 3,466 | `a6fd47c3aebce3f06997614f9004aab3d526843cf65a4bc218ac44e7650fc250` | `f108664b93bebb92a79c16734d61d4c3cb86f653522da02cfe2569a1438e3479` |
| 40 | 136,926→140,343 | 3,417 | `bb404efdbac5cb2b4bd4c76bdd9d0e19c75a8b435f42c35c097e1d64fb5db758` | `705f259111693fb588ee928fa808e1398155a4337feb8a2ef53253eca796fbe9` |

每份报告再次满足 exact=enumeration、old overlap=0、cell-SAT=SAT。
五个候选两两不同副同位类，并且都不同于此前默认 steps 14--35 的
22 个类。step 36 和 39 分别是约 18 分钟、52 分钟的困难 SAT；耗时
从未被解释为 UNSAT。blockers 现为 140,343，本批最低 3,417 仍未改善
Phase 4 的 CEGIS 3,352，更未改善全局 778。

#### phase-false 分支 step 41（迁移后恢复审计）

从 step 40 的 140,343 blockers 改用 Kissat `--phase=false`、
`--seed=2026081601` 做无证明探索，求解器在 3,148.006 秒后返回
`SAT_VALIDATED`。完整模型逐子句验证通过；候选是合法 reduced Latin
方阵，旧 blocker overlap 为 0，独立 DP 与具体枚举均为 **3,514**，
cell-SAT 给出列见证 `(9,8,7,6,10,0,1,5,2,3,4)`；blockers 增至 143,857。

- candidate/state SHA-256：`39df6d0c1e3b14e2d3114fa256af7e4c4a729012d4b2143392254c2760c0efb5` / `a9d538aa3d00e1e4ce28dfb44838b55327aa8c0eb8f7bdee87f4f4ae6af3ffe3`；
- canonical CNF：18,685,968 clauses、1,545,104 variables、359,298,285 bytes，SHA-256 `a738e18e65bc84b954780362a649924597717a70a342ee22bbf4bd4f55c296e9`；
- SAT manifest SHA-256：`c8c2b2c2b3abb6492b9d737265312086c6c394cc03c87ac482f5bc796bb293ed`。

2026-08-24 恢复时重新运行 `latin_verifier.py`、两-mask DP 与
`transversal_sat.py`，分别得到 `LATIN order=11`、3,514、SAT 及同一
列见证。该结果明确不是反例，也没有 UNSAT/DRAT/LRAT 声明；fresh
verified global minimum 仍为 **778**。随后从本 state 启动 step 42，
继续使用 phase-false 分支和 seed `2026082401`。

### 2026-08-24—25：Phase 7 新低盆地与全局 CEGIS 续跑

#### k=17 低类的长链强化

从两个已验证、彼此不同副同位类的 k=17 下降终点继续 1,000-step hybrid，
每步精确评分 16 个完整 hybrid proper-trade 候选：

| start | seed | exact evals | best step | best T | best SHA-256 | report SHA-256 |
|---:|---:|---:|---:|---:|:---|:---|
| 1,486 | 2026082402 | 16,000 | 532 | 1,466 | `f776f7dd7520928ed96f5f2a054f96d3bccfc4bf5a7b9c2caf321046cf364ab3` | `a69a7a5e249421021e25fe8ef8da887c5570507bdfc334914369b3bcf7782ae6` |
| 1,501 | 2026082403 | 16,000 | 353 | 1,455 | `8e5ec0fab953e12777c2d565a462361c9f0ee0c2a8ff20e5d9fb0e1fcf634864` | `eeeb4ae2ebab552025868732cbd4ad1ded27e6c14bd494c5fbd4c2d1efc57e84` |

两份 best 均经 fresh Latin/DP/cell-SAT 验证，分别为 1,466、1,455；
二者彼此不同副同位类，也都不同于 T=778、T=1,433 和两个输入类。
随后每个起点各做 300-step PatternBoost（1,800 外层 + 7,200 强化 exact）
以及 5,000 improper proposals。PatternBoost 均 best_step=0；improper 分别
产生 3,491、3,519 个 unique exact proper returns，均未改善起点。
PatternBoost JSON SHA 为 `502badcb3cc5f111c47673b4fa8a53f9bac595b779b15855a1b6ec94dedef10c`、
`8922137c86914ec855472d30937cf3789da1fe36c6ae1127f0fb1683c2acb46a`；
improper JSON SHA 为 `eb883a2472fc2a191b48ccc61c9f68f3fae27c56039ece872da1884dff3544df`、
`c8e7872188a70c068e7365e5a53ed1dd93bed6ae4eac4f9d69ebffac67ab1398`。

#### phase-false global CEGIS steps 42--43

| step | blockers before→after | T | candidate SHA | report SHA | solver seconds |
|---:|---:|---:|:---|:---|---:|
| 42 | 143,857→147,236 | 3,379 | `3a35bd7b7276987aa1984e39eb3a9e0077e08042f6506c0f9693b336ac7294d7` | `b86dcad7edf88a8208aea1cd9c8589197c8acca5a2a0f2fa63dc0a78a3e5ccaa` | 2,953.848 |
| 43 | 147,236→150,688 | 3,452 | `5634da4881666732761f9c2aab7fb59df267ff7b734fc41e84c103f8d67ec969` | `93a0daaaf9a2eda2d8b516d1f8403f713a04beeb309ac99f3cb185eb94692dfa` | 2,450.550 |

两步均为 `SAT_VALIDATED`，完整 model replay、Latin/reduced、old overlap=0、
DP=具体枚举、cell-SAT 全部一致；与 steps 14--41 所有候选逐一比较后
均只与自身副同位。CNF SHA 分别为
`5e0e793450843799eae36608a068affd8da85eb5a0fd0c1186ff571373653e51`、
`049b0f29e02ddb71833a0f2b6fcd04188b2fa6665db5a347855efa697223b1f9`。
本批全为正计数 SAT，没有 UNSAT 或证书声明。

#### T=1,425 新盆地

以 T=1,455 和 T=1,466 为目标分别构建 radius-20 Hamming blocker master，
两者均在恰改 18 个内部格时返回新类：T=2,873（candidate SHA
`460d5ec0017e369164d94de4aac8f4e0ace10aa75abe052079aced51379f29f4`）
和 T=2,773（candidate SHA
`d8096fe341889d2c26abcd729bcd8226286b231a6a967d9fef3154445e570d85`）。
两份跳点均经 Latin/DP/cell-SAT 审计且彼此、目标及既有低类均不副同位。

各做 16,000 次 hybrid exact 下降。第一跳回到与原 T=1,455 终点副同位的
T=1,455 方阵；第二跳在 step 597 降到 **T=1,425**，best/report SHA 为
`3b5566d41eabb4979f669e26ee119f5d4f1022e49877658b93165a65619d03a6`、
`48907727d861528042233357937db607e40b5ccc7469dd406b69c3029c045ede`。
fresh 验证给出 Latin、DP=1,425、cell-SAT 见证
`(9,7,6,1,10,4,3,8,5,2,0)`。1,425 仍为正，故不是 Ryser 反例；
它改善本项目的非 Wanless 低盆地记录，但全局 fresh verified minimum
仍是公开 T=**778** 方阵。

#### T=1,425 盆地强化与三个互异 Hamming 出口

对 T=1,425 方阵继续三种局部强化，均未刷新起点：seed `2026082506`
的 PatternBoost 做 300 outer steps（9,000 次 exact 评分）、seed
`2026082507` 的 hybrid restart 做 16,000 次 exact 评分、seed
`2026082508` 的 improper walk 做 5,000 proposals/3,123 unique exact
proper returns。三份报告 SHA-256 依次为
`edbf8da68dc2455af31f12069a772e4d1ecb4cd08d51aeb0bea2069c7be1fae4`、
`aef9417bda57ab0cf0c7c05e78458dba3e1a69347ec601d9d2116864258b7525`、
`976125e483f98480478f477b5bcb5566af804543fa3f1aad7f6bb04dacd704d0`。
三者 best 都是原方阵 SHA
`3b5566d41eabb4979f669e26ee119f5d4f1022e49877658b93165a65619d03a6`。

随后在 radius 20 master 中逐次排除已见候选，得到前三个互异出口；每个
均为 `SAT_VALIDATED`、old-blocker overlap=0，且 Latin、DP、具体枚举、
cell-SAT 一致：

| jump | changed cells | jump T | candidate SHA | report SHA | descent seed | descent best T |
|---:|---:|---:|:---|:---|---:|---:|
| 1 | 18 | 2,865 | `ef91957fb66a862e341918b526311130a37c15f15041a28ab039ddf16fe2773c` | `4c2018befa6dc162945defc8b8886f5fae87e688c4127a05facef8a0acb1d86a` | 2026082509 | 1,425 |
| 2 | 18 | 1,662 | `f81e12082f6cc3014eb0226c9480d859626a99d93b6cf2eb78c7201335f86da9` | `06296a984261b3a94adf25e31c2b810cb1cbb5b7a20731c71dec08e936cad019` | 2026082510 | 1,455 |
| 3 | 20 | 3,171 | `f7231f170287b97e25a8c10d0f536ce0b7092655e6c8ccd575425c11a570cca2` | `35989fe1de1efa81e6b3be8c8a0dcdb6a0e9b031d1c61b56e8c4cd268ae1139a` | 2026082511 | 2,510 |

三次下降各做 16,000 次 exact 评分。jump 1 在第一步精确回到原
T=1,425 方阵；jump 2 在 step 662 得到 T=1,455，best/report SHA 为
`ca4ad6ac0069a451f280104ec3ed97ef8d42d8fead507c3cacbf7ca990338c04` /
`0e75e043d1171a5ef731db6290e5f7f1ae3d60c2efc33c52f10fa74dfa2038f3`；
exact paratopy witness 证明它属于先前的 T=1,455 类。jump 3 在 step 922
只降到 T=2,510，best/report SHA 为
`5b1350f34109ca23f4b20661ba83104cd8469d331ef1daba7a9721b3d8c767ad` /
`2fc7dd18f09ad6639151134daa14745e0c8d440d772e0bd5fd7f71781ca35e42`；
它与 T=778、T=1,425、T=1,455 均不同副同位类。fresh 复核再次给出
DP=枚举=1,455/2,510 及 cell-SAT 横截线见证，故均不是反例。

#### phase-false global CEGIS step 44

从 step 43 的 150,688 blockers、seed `2026082505` 继续，求解器返回
`SAT_VALIDATED`；blockers 新增 3,482 至 **154,170**。候选 SHA-256 为
`bfbc14c35711bfe13c5e4bd18ed632d67e2cd0ff712e99dce32d2efb793e9a08`，
报告 SHA-256 为
`64bba65ee2d755d9acfc6493defe9a3f3875c3dc8969d72301d6df0214865c88`，
canonical CNF/manifest SHA-256 分别为
`1a4810b95610ba298443275158b041736052525a0278b9b5fc7bbdf9329b6a91`、
`b7cd76a913f5ef96598b497ffc536cc93c5e580d161a2ed41483c65da9914ec0`。
完整外部 model replay 通过；fresh `latin_verifier.py`、two-mask DP、
具体枚举、cell-SAT 分别得到 Latin、3,482、3,482、SAT，见证为
`(9,7,6,8,3,2,0,1,5,4,10)`。与此前 33 个全局 CEGIS 候选逐一精确
比较，无副同位匹配。该步仍是正计数 SAT，不是反例，也没有
UNSAT/DRAT/LRAT 声明；全局 verified minimum 仍为 **778**。

### 2026-08-26—27：Phase 8 新 T=1,491 类与全局 CEGIS 续跑

#### phase-false global CEGIS step 45

从 step 44 的 154,170 blockers、seed `2026082601` 继续。Kissat 在
9,358.235 s 后 exit 10，完整 model replay 后状态为 `SAT_VALIDATED`；
候选为合法 reduced Latin 方阵，old-blocker overlap=0，fresh DP、具体枚举
均为 **3,441**，cell-SAT 见证为
`(9,8,7,5,2,1,3,4,0,6,10)`，blockers 增至 **157,611**。
candidate/report/CNF/manifest SHA-256 依次为
`4380f64f34a20aa551b0c18a94b1ed9a06e1cffdc0e86423411a330325cc68ef`、
`e9eb54c57758f03c262cd787a351fa63ac76231223118bdca185b234a599a795`、
`74c4ccc8d82128c61f684d0f29aa24c853ab9457ce35cb5a853ecf3a60bc2850`、
`0e61cce2dc92f1154e6fa4dfc7a77911a03176a974e09124930d9aef1d652cf2`。
它与此前 34 个 global CEGIS 候选逐一精确比较均不副同位。该步仍是正计数
SAT，无 UNSAT/反例声明。

#### T=1,425 的 deterministic beam 到 depth 5

以 T=1,425 方阵为根，beam width 32、四 worker、exact paratopy 去重的
确定性 hybrid-trade beam 完成 depth 5：36,811 次新 DP、36,812 visited
states，报告 SHA-256
`6b7e243f973da2ae8564608c72c6418e39ffb65c68ab00e06c284e7d1166698a`。
各层 `generated/unique/fresh/raw-min/frontier-min` 为：

| depth | generated | unique | fresh | raw min | frontier min |
|---:|---:|---:|---:|---:|---:|
| 1 | 416 | 303 | 303 | 1,477 | 1,477 |
| 2 | 13,964 | 8,880 | 8,758 | 1,425 | 1,491 |
| 3 | 13,771 | 9,779 | 9,179 | 1,475 | 1,475 |
| 4 | 13,859 | 9,948 | 9,290 | 1,475 | 1,491 |
| 5 | 13,604 | 9,789 | 9,281 | 1,466 | 1,466 |

全程 best 仍为 depth 0 的 T=1,425 原方阵；best 文件与起点逐字节相同并
重新通过 Latin/DP/cell-SAT。由于每层只保留 32 个副同位类，这只是严格
可复现的有限 beam 负结果，不是完整五步球下界。

#### T=1,425 的 Hamming exits 4--8 与下降

在相同 radius-20 master 中逐次加入 full-interior no-good，得到五个新的
`SAT_VALIDATED` 出口；每个均满足 old overlap=0，且 Latin、DP、具体枚举、
cell-SAT fresh 一致：

| jump | changed | jump T | candidate SHA | report SHA | descent seed | descent best T | descent best SHA |
|---:|---:|---:|:---|:---|---:|---:|:---|
| 4 | 20 | 3,332 | `7619ab355307a2e054fe5f07f2a7439fdee4bba825ef4a3ded347d9dffac4f02` | `4a56ff63129461bd7bb6be1be1874866881fa2b095418c39f9d60ade8edf3477` | 2026082602 | 2,417 | `0fdc5febdba4680a376e6dfdec8c0f95dbe1aad4283b5e51d292d473c2e07cdc` |
| 5 | 20 | 3,002 | `f27e2fa821f2bd20755525a272bdc18dfe79df58f2c0967e60a6ca899e648602` | `8a53f2e24958c4a901fbcbddfad0575991827d3a16f95bab9370eec89300036a` | 2026082603 | **1,491** | `40b17c2256adabd43a2a6725b809fdb99bf5fcf76417c12f361173d74312862e` |
| 6 | 18 | 1,588 | `f0a1d296e5e34d9ac75b90cee104e228a9abbf5a2fb8b59c941a080e6e8301d0` | `5f98437a3f94df1a45f0e789edcb08ec3b1bbe5111c2a537e274a2644b1157b0` | 2026082604 | 1,466 | `4f6e76c0bb515d759ace97e41998c8158fff53c79c368a15a27229ac9f56af0a` |
| 7 | 20 | 2,910 | `b54d452677a41c71f62d13005f3c1641fadcfd17ff0e60610eac06071920c814` | `2195818bef5b399e4794047104b5212300bd04a3e601e505725e4b0609471d90` | 2026082605 | 1,501 | `96549e457e2fa5c224e120aebee3ed497dd9193b7c5cde9141f6d6924d74e25f` |
| 8 | 20 | 3,195 | `4acef739e2340b8383ab5d368a525358b8caf326bff46e8055a6bcd6182e45e8` | `3a99fa43fe3a97528702c3b711d6e185fe36f5b386237e05c3cad1ada2903e82` | — | — | — |

前四条下降各做 16,000 次 exact 评分，报告 SHA 依次为
`35721bc0caed53b541b2d114d0ebc1dacfd14f08ae5f315a25d24c7c03b30cd8`、
`894468d580876ad815bbce414700f1a9e800004ec4ec281600120748ce998be9`、
`59024493068a0ead8a18f44cfe1afa50290f6d8917ad89e7f531c9f1d0a9d3ce`、
`8b686867212ac98f3045e6ff28c4c565797be98c46f2f4f45bd886184db5bde7`。
exact paratopy 分类显示 T=1,466 与此前 T=1,466 类相同，T=1,501 与此前
T=1,501 类相同；T=1,491 则不同于 T=778、1,425、1,433、1,455、1,466、
1,501 的既有低类，是新的低盆地，但仍为正计数。

#### 新 T=1,491 类的首个 Hamming 出口

以新 T=1,491 方阵为目标，radius 20 master 在 18 个内部格改动处返回
T=**1,595** 的新类；candidate/report SHA-256 为
`6f5427d7e1730e9721fbd5d2035e373b3dc7a941b3b4f3a297aea2af7cd5a415`、
`b94259b69cdd99bd4cd24cf9aa8849dfeff8bd92322383d959fe8cee661da0c7`。
CNF/manifest SHA-256 为
`5f815af5edf0eddcb05ff659323475573bda3b9e6dfc963e16285c309b0ad65c`、
`520af352a1d0db975c3d54686e66451e550a0b7df02797f9239d372246626475`。
fresh Latin、DP=枚举=1,595、cell-SAT 见证
`(9,7,6,3,10,2,0,5,8,1,4)` 全部一致；与已记录低类和 T=1,425 的
