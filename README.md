# Ryser 奇阶拉丁方横截线猜想：11 阶计算攻击

本仓库寻找一个 **没有完整横截线的 11×11 拉丁方**。这仍是实验性搜索；
“横截线很少”不等于“没有横截线”。

## 定义

阶数为 \(n\) 的拉丁方是一个 \(n\times n\) 矩阵，使用符号
`0..n-1`，每行和每列都恰为这些符号的一个排列。完整横截线由每行恰好
一个格子组成，所选列互异且所选符号互异。等价地，它是一个列排列
\(\pi\)，使得 `L[r][π(r)]` 也构成 `0..n-1` 的排列。

Ryser 猜想的当前形式是：每个奇数阶拉丁方都存在完整横截线。

## 截至 2026-07-25 的文献边界

- McKay、McLeod、Wanless 在 2006 年对所有阶数不超过 9 的拉丁方完成
  计算枚举；9 阶遍历了 115,618,721,533 个同位类，并用两套独立程序
  计数。9 阶最小横截线数为 68，达到最小值的主类唯一。
  原始论文：[The number of transversals in a Latin square](https://doi.org/10.1007/s10623-006-0012-8)。
- 论文作者维护的[横截线数据页](https://users.monash.edu.au/~iwanless/data/transversals/)
  发布了 9 阶 68 条实例；同页目前列出的 11 阶最好已知实例有 778 条，
  并明确注明未必最小。
- Montgomery 的工作证明了充分大阶拉丁方存在 \(n-1\) 个格子的部分
  横截线，但没有解决奇数阶完整横截线：
  [A proof of the Ryser-Brualdi-Stein conjecture for large even n](https://arxiv.org/abs/2310.19779)。
- 2026 年的最新研究资料仍把奇数阶完整横截线陈述为猜想。因此，在已
  完成全枚举的奇数阶 `n≤9` 之后，`n=11` 是第一个未解决的奇数阶窗口。

历史注记：Best 与 Wanless 核对了 Ryser 原始文献；“奇数阶至少一条完整
横截线”确实出现在 1967 年文献中，而常与之混淆的奇偶计数加强版并非
同一陈述，且加强版在奇数阶是假的。见
[What did Ryser Conjecture?](https://arxiv.org/abs/1801.02893)。

## 工具与独立性

- `latin_verifier.py`：格式、行列排列及规范化检查。
- `transversal_counter.py`：按行、已用列 mask、已用符号 mask 的精确 DP。
- `transversal_sat.py`：独立的逐格布尔编码；SAT 时输出见证，UNSAT 时
  输出 DIMACS 与 RUP-only DRAT。
- `drat_rup_checker.py`：不导入 SAT 求解器、不复用其传播代码的独立
  addition-only RUP 重放器。
- `baseline_experiments.py`：群表、已知构造和固定种子随机基线。
- `latin_trade_search.py`：保证保持拉丁性质的行/列 cycle bitrade 搜索。
- `latin_lns.py`：对 3–5 条行或列做有界精确子阵补全，并提供独立精确
  DP 前缀缓存与结构特征。
- `patternboost_search.py`：固定种子的代理排序、显式探索、退火/tabu 与
  两线强化；所有写入报告的 `T(L)` 都来自精确计数，而非模型预测。
- `cegis_search.py`：精确回溯主模型与独立 cell-SAT 检查器组成的 CEGIS
  原型；每轮把新横截线位置排列加入主模型。
- `milp_cegis.py`：SciPy/HiGHS one-hot MILP 主模型；其可行解只作候选，
  后端 `infeasible` 或资源停止状态不作数学证明。
- `batch_milp_cegis.py`：以上述 MILP 主模型批量加入候选方阵的全部横截线
  位置 blocker，并用独立 DP、完整位置枚举及 cell-SAT 交叉检查；其后端
  `infeasible`、资源/预算/迭代停止均明确不是数学证明。
- `sat_master.py`：确定性的 reduced-Latin PicoSAT 主模型；精确编码位置
  blocker，但 PicoSAT 的 `UNSAT`/`UNKNOWN` 只作为后端状态。
- `sat_batch_cegis.py`：从种子方阵的完整横截线枚举开始，按 SHA-256 排名
  批量加入位置 blocker；每个 SAT 候选都重新经过拉丁/reduced、聚合 DP、
  唯一有序的具体枚举和独立 cell-SAT 检查。结果对象对 history、配置、
  provenance 等嵌套证据作不含 `dict`/`list` 的深度不可变快照；构造时按
  exact history schema 校验逐轮 blocker/seed/status 算术，并重新计算 retained
  best 的 DP、具体枚举、SHA 和 witness。CLI 通过显式 thaw 生成独立 JSON，
  同时拒绝非有限值或 proof flag overclaim。冻结 mapping 拒绝普通属性赋值、
  删除、重复初始化和继承；直接 `object.__setattr__`、`ctypes` 或篡改受信校验
  代码不在威胁边界内。生产模块不导入 SciPy/MILP。
- `provenance.py`：记录解释器、平台、命令、源码和输入 SHA-256。

独立性的关键点是：DP 按 `(列集合, 符号集合)` 计数；SAT 工具则把 121
个格子分别编码为布尔变量，用行、列、符号三组 exact-one 约束判断存在性，
两者不共享搜索状态或递归。

## 对称性边界

独立置换行、列、符号（同位变换）保持横截线数；置换
`(行,列,符号)` 三个坐标（副同位/主类变换，含转置）也保持横截线数。
所以可安全地把第一行和第一列规范化为 `0..10`。

启发式去重只用于合并已访问状态，不得以未证明的结构限制生成器。任何
声称穷尽的计算都必须覆盖每个同位/副同位类的代表，或为破对称约束给出
每个主类都能满足它的证明。

## 方阵文本格式

每行使用空格分隔的整数；空行及以 `#` 开头的行忽略。例如：

```text
0 1 2
1 2 0
2 0 1
```

## 最终反例证书格式

若找到候选 `L`，建立 `certificates/<sha256-prefix>/`：

- `square.txt`：字面 11×11 方阵；
- `manifest.json`：方阵 SHA-256、命令、源码哈希、提交号（如有）及
  Python/求解器版本；
- `dp_count.json`：独立 DP 的精确结果，必须为 `0`；
- `transversal.cnf`：从该字面方阵生成的 DIMACS；
- `transversal.drat`：以空子句结束的 DRAT 反驳；
- `external_check.txt`：第三方 DRAT/LRAT checker 的完整命令、输出和版本。

只有拉丁检查通过、DP 精确计数为零、SAT 编码 UNSAT、DRAT 与外部 checker
均通过且所有哈希一致，才可称为反例。

## 第一轮与 Phase 2 结果

- 9 阶文献实例：拉丁检查通过，DP 精确计数 `68`，独立 SAT 找到横截线。
- 11 阶 100 个固定种子随机补全：`3352..3691`，均值 `3493.48`，
  中位数 `3486.5`。
- \(Z_{11}\) 及其仿射同位方：`37851`。
- Wanless 公开的 11 阶低记录：`778`。
- cycle/composite-cycle bitrade 搜索：5,301 步、10,964 个精确评分邻居；
  从随机 3352 起点降至 3308，但全局最低仍为 `778`。
- 精确回溯 CEGIS：200 轮、200 个不同位置 blocker，轮内最低 `3326`。
- Phase 2 多线 LNS 扫描：首个固定种子只产生 63 个可精确评分候选，补扫
  后累计 263 个 SHA-256 互异候选；候选最低为 `2169`，没有低于起点
  `778`。
- 四条固定种子 PatternBoost 轨迹共完成 500 步、2,000 个外层精确标签，
  另有 8,000 次两线强化精确评估；四条轨迹最低均为起点 `778`。
- SciPy/HiGHS MILP CEGIS 完成 8 轮、累计 8 个 blocker 后触发后端资源
  限制，轮内最低 `3475`；该停止状态不是不可行证书。

所以截至 Phase 2 **没有找到反例**。当前最低方阵在
[`artifacts/patternboost_best_order11.txt`](artifacts/patternboost_best_order11.txt)，
它仍有 778 条而非零条横截线。fresh 检查给出：拉丁检查通过，完整 DP
精确计数 `778`，独立 cell-SAT 为 `SAT`。

当前环境没有 OR-Tools CP-SAT、PySAT 或 QBF 求解器，相应后端也尚未在本
仓库实现；因此没有把它们列作已执行比较，也没有用替代结果模拟其结论。

## 可复现实验

完整种子、哈希和原始输出见 `research_log.md`；机器可读清单见
`artifacts/manifest.json`。历史实验 JSON 保持不可变并记录运行时源码
哈希；2026-07-30 的事后改动仅加固 CLI 写出安全、测试和文档，详见研究
日志。测试入口为：

```bash
/opt/anaconda3/bin/python -m pytest -q
```

关键复现命令：

```bash
ryser_repro_dir=$(mktemp -d)
/opt/anaconda3/bin/python transversal_counter.py tests/data/order9_min68.txt --json
/opt/anaconda3/bin/python transversal_sat.py tests/data/order9_min68.txt --json
/opt/anaconda3/bin/python transversal_counter.py artifacts/best_order11.txt --json
/opt/anaconda3/bin/python transversal_sat.py artifacts/best_order11.txt --json
/opt/anaconda3/bin/python patternboost_search.py artifacts/best_order11.txt \
  --seed 2026072611 --steps 125 --pool-size 16 \
  --exact-candidates-per-step 4 --temperature 1200 --cooling 0.995 \
  --tabu-tenure 128 --max-nodes 200000 \
  --intensification-interval 25 --intensification-steps 50 \
  --output "$ryser_repro_dir/patternboost_order11_run1.json" \
  --best-square "$ryser_repro_dir/patternboost_order11_run1_best.txt"
/opt/anaconda3/bin/python milp_cegis.py --order 11 --max-blockers 300 \
  --objective-seed 2026072604 --time-limit 10 --node-limit 50000 \
  --mip-rel-gap 0 --output "$ryser_repro_dir/milp_cegis_order11.json" \
  --best-square "$ryser_repro_dir/milp_cegis_order11_best.txt"
/opt/anaconda3/bin/python sat_batch_cegis.py \
  --initial-blocker-square artifacts/best_order11.txt \
  --expected-initial-count 778 --batch-size 64 --max-blockers 10000 \
  --max-iterations 10 --selection-seed 2026080401 --prop-limit 1000000 \
  --output "$ryser_repro_dir/sat_batch_cegis_order11.json" \
  --best-square "$ryser_repro_dir/sat_batch_cegis_order11_best.txt"
```

所有写文件的 CLI 都采用 exclusive-create：目标已存在、与输入同路径或
多个输出互为别名时会在计算前拒绝。上面的临时目录因此既保护冻结产物，
也使命令可以直接复跑。

`sat_batch_cegis.py` 在 preflight 后只解析一次实际 input/output 路径：输入
字节、输入 SHA 和 provenance key 都绑定同一个 frozen resolved input；每个
输出父目录则立即以 directory FD 固定真实 device/inode。solve、staging、
exclusive hard-link、rollback 与 cleanup 全程只通过该 FD 和叶名操作，因此
即使祖先目录在 solve 或两次 publish 之间被改名、替换或 symlink retarget，
两个产物仍不会被导向 foreign 目录。JSON 与 companion 采用私有 staging 和
成对发布；每个 stage 的打开 FD 与 `fstat` identity 保留到整对结束，每次
hard-link 后立即用 parent dirfd 检查 final inode，仅匹配 held stage FD 才算
发布成功。失败回滚会按 inode 身份隔离并恢复竞态产生的 foreign 文件，不会
留下半对 owned 产物；stage cleanup 同样只删除 held inode，stage/final 的
foreign replacement 均保留。恢复冲突时保留同一 frozen parent inode 内的
recovery leaf 并报告其名称。

有 checked best 时，`--best-square` companion 是 canonical square。若首轮
即以 `BACKEND_UNSAT`/`BACKEND_UNKNOWN` 停止，CLI 仍 exit 0 并保存完整
JSON/history/provenance；`best_square`、`best_count` 和 `best_sha256` 保持
`null`，companion 明确写为 `# NO CHECKED SAT CANDIDATE` marker，绝不把它
称作方阵。JSON 的 `companion_artifact` 记录 sidecar 的 kind、ASCII text 和
字节 SHA-256，必须与实际 companion 严格相等。

provenance 还在 solve 前冻结 working directory、`PATH`、locale、
`PYTHONHASHSEED`、`TZ` 等明确白名单环境项，以及可用的关键 process resource
limits；不会收集任意环境变量或秘密项。

该工具的所有终止状态都保持
`is_mathematical_certificate=false`。`BACKEND_UNSAT` 与
`BACKEND_UNKNOWN` 不是 PicoSAT 证明；`BLOCKER_LIMIT` 和
`ITERATION_LIMIT` 只是资源边界。`ZERO_FOUND` 仅表示候选通过了本轮五项
内存 gate（拉丁、reduced、聚合 DP 为零、具体枚举为空、独立 cell-SAT
UNSAT）；仍须按“最终反例证书格式”生成并外部验证完整证明包，才可称为
反例。运行会保存已检查候选中的最优者，即使其计数没有改进历史基线 778；
这不会改变全局实验最低值。

无解证书管线可在已知无横截线的二阶方阵上复现：

```bash
ryser_proof_dir=$(mktemp -d)
/opt/anaconda3/bin/python transversal_sat.py \
  tests/data/order2_no_transversal.txt \
  --cnf "$ryser_proof_dir/order2.cnf" \
  --proof "$ryser_proof_dir/order2.drat" --json
```
