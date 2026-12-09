# 环境规范 · 批量 I/O、ptrace 税与跨内核分工

> 第 15 轮按外部技术建议固化。所有条目都有本沙盒实测支撑，见
> `third_party/round15_evidence/MEASUREMENTS.json`。

## 1. 核心分工（一句话）

**proot（或等价容器）只负责「进入执行」；一切批量 I/O——解包、拷源码、做快照——放宿主侧。**

proot 靠 ptrace 拦截带路径的系统调用做用户态重定向，guest 里每次
`open/stat/chmod/mkdir` 都要陷入 ptrace 停顿、做一次路径翻译再放行。
ubuntu-base 有数千个小文件、每个文件解包要 5~6 个系统调用，是十几万次截停，
再叠上文件系统开销，慢是乘出来的。构建本身在 proot 下慢两三成（还是 ptrace 税），
单次实验可接受，**不要在 proot 里跑特别重的全量构建**。

## 2. 本沙盒的归因修正（重要，别顺着改口）

用户推测「上一轮解包慢的主因是 proot」。**对本沙盒该次事件不成立**：

- 上一轮终止的进程是宿主侧直接执行的 `tar -xzf ... -C /data/workspace/ubuntu2404_rootfs`，
  命令里没有任何 proot；本轮 A/B/C 三组也都是宿主侧纯 tar/bsdtar。
- A 组解到 virtiofs：150.2 s 只出 584 个文件，报
  `Cannot hard link to 'usr/bin/perl': Function not implemented`。
- B 组**同一条命令**只把目标换成 overlay2：1.2 s 解完 2554 个文件，`rc=0`。

真正原因是 **virtiofs 不支持 hard link**（叠加 utime EPERM），ubuntu-base 含大量硬链接，
每个失败重试乘上小文件量导致卡死。用户预测「宿主侧纯 tar 秒级到十几秒级」完全成立，
1.2 s / 0.6 s 实测印证。**改的是原因，不是结论**；工程原则照单全收。

| 组 | 命令 | 文件系统 | 是否过 proot | 结果 |
| --- | --- | --- | --- | --- |
| A | `tar -xzmf` → `/data/workspace` | virtiofs | 否 | 150.2 s 超时，584 文件，hard link 失败 |
| B | `tar -xzmf` → `/tmp` | overlay2 | 否 | **1.2 s**，2554 文件，rc=0 |
| C | `bsdtar -xzf` → `/tmp` | overlay2 | 否 | **0.6 s**，2554 文件，rc=0 |

**规范**：镜像与工作目录都放本地盘（overlay2 / tmpfs），避开 virtiofs、drvfs、网络盘；
非 root 解包不需要保留属主（`tar` 自动丢 owner 无妨，guest 里是假 root）。
`Cannot mknod` 警告可忽略：`/dev` 走 bind，不用树里的节点。

## 3. 进入 guest 的正确姿势

标准写法（在 proot 可用的环境）：

```bash
proot --kill-on-exit -0 \
  -r ~/lab/rfs \
  -b /proc -b /sys -b /dev \
  -b ~/lab/out:/out \
  /bin/bash --login
```

- `-0`：假 root，`dpkg`/`apt` 必需；真实 uid 不变，setuid 位不当真
- `-r` 时 proot 默认绑定宿主 `/etc/resolv.conf`、`hosts`、`nsswitch.conf`、
  `host.conf`，DNS 直接可用；与真容器相反，**proot 共享宿主网络栈**，
  宿主 `127.0.0.53` stub 是通的，不用改 resolv.conf
- `/proc` `/sys` `/dev` 显式绑上，别省

进 guest 后两个可选小修：

```bash
echo 'APT::Sandbox::User "root";' > /etc/apt/apt.conf.d/99proot
printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d && chmod +x /usr/sbin/policy-rc.d
```

### 本沙盒的等价路径（实测）

proot 5.1.0 从 jammy universe deb 用户态解包（补 `libtalloc2` 后 `--version` OK），
但 **exec 客户程序一律 `terminated with signal 31 (SIGSYS)`**——宿主 seccomp 拦 ptrace，
与第六轮结论一致。`-r <rootfs>` 同样失败。

本沙盒实际用 `bwrap` 承载等价语义：

```bash
env -u LD_PRELOAD bwrap --unshare-user --uid 0 --gid 0 \
  --bind <rfs> / --dev /dev --proc /proc \
  --bind <out>:/out --chdir / /bin/bash -c '...'
```

| 原方案（nspawn / proot） | 本沙盒等价做法 |
| --- | --- |
| `--bind-ro` 只读挂源码 | bwrap 用 `--ro-bind`；或进 guest 前 `cp -a` 一份源码进 rootfs，原始 checkout 从不进 guest；偷懒做法照常 bind，事后用 `git status --porcelain` + SHA-256 清单证明未被改写 |
| tmpfs / ext4 loop 做金环境 | 都要 mount 权限 → 改成 `cp -a --reflink=auto ~/lab/rfs ~/lab/rfs.gold`（btrfs/xfs 秒级 CoW；ext4 退回普通拷贝或宿主侧 tar，不经 ptrace 很快） |
| `--bind=out:/out` | `--bind <out>:/out`，无变化 |
| proot 默认绑 resolv.conf | bwrap **不会**自动绑，需显式 `--ro-bind /etc/resolv.conf /etc/resolv.conf`；本轮 guest 内 `apt-get update` 曾因 DNS 失败，改走宿主侧下载 deb 再解包解决 |

留痕清单（`dpkg-query`、工具链版本、`SOURCE_DATE_EPOCH`）不受影响，照旧在 guest 里生成。

## 4. 跨内核那一半：proot 给不了，仍然要 qemu

**写死这条边界：proot / bwrap 永远共享宿主内核。** 本沙盒宿主内核
`6.6.69-cube.guest.3.3.1.2-gb0027f4cd117`。

无 root 时的 qemu 路线：

```bash
ls -l /dev/kvm                       # 有权限就 -enable-kvm；没有就 TCG
truncate -s 512M ~/lab/rfs.ext4      # 必须先建文件
mkfs.ext4 -q -F -d ~/lab/rfs ~/lab/rfs.ext4   # e2fsprogs ≥1.43，-d 直接灌目录
qemu-system-x86_64 \
  -kernel /boot/vmlinuz-$(uname -r) -initrd /boot/initrd.img-$(uname -r) \
  -append "root=/dev/vda rw console=ttyS0" \
  -drive file=~/lab/rfs.ext4,format=raw,if=virtio -nographic
```

> ⚠️ 用户给的 `mkfs.ext4 -d DIR -F FILE` 在 e2fsprogs 1.46.5 上需要先
> `truncate` 创建指定大小的镜像文件，否则报
> `The file ... does not exist and no size was specified`。本轮实测补一步后
> 0.7 s 生成 512 MB 镜像，`debugfs -R "ls -l /etc"` 不 mount 即可校验。

镜像里文件属主是当前 uid（实测 1000/1000），setuid 位在非 root 解包时已丢
（`su`/`passwd` 为 `-rwxr-xr-x`）——**当测试盘用没事，别当发行盘**。

### 本沙盒的四项前置（实测全缺）

| 前置 | 状态 |
| --- | --- |
| `/dev/kvm` | MISSING（只能 TCG） |
| `/boot/vmlinuz-*` | MISSING（本沙盒是容器，没有宿主 `/boot`；用户说的「现成第一个跨内核数据点」在此不成立） |
| `/boot/initrd.img-*` | MISSING |
| `qemu-system-x86_64` | MISSING |

镜像制备这半段**可行且已留痕**；qemu 启动内核这半段**四项前置全缺**，
跨内核维度仍是外部条件。要测更新内核，需在能跑 qemu 的环境下载
`linux-image` deb、往 initrd 补模块后重打包（解包/重打包 initrd 本身不需要 root）。

## 5. 分工与留痕

- **proot / bwrap 管 userland 维度**：官方 deb 能不能跑、regen 物是否一致
- **qemu 管内核维度**：不同内核下的字节级/行为一致性
- 两头共用**宿主侧那份带 SHA-256 留痕的金目录**，每次实验从金目录
  `reflink` 出一份，输出落 `/out` 并附 manifest
- 本轮已兑现 userland 那一半（见 §6）；`regen_cross_kernel = NOT_EXECUTED`

## 6. 本轮兑现的 userland 数据点

宿主侧 1.2 s 解出 Ubuntu 24.04 rootfs，从 noble pool 取 3 个 deb 补
`libgomp1` / `libncurses6` / `libsqlite3-0`（宿主侧解包），`ldd` 11/11 齐备。

bwrap 进入后，第 14 轮标 `ABI_INCOMPATIBLE_ON_HOST` 的**官方 ubuntu-2404
soufflé 二进制**：

- `--version` → `Version: 2.5 (2.5)`，rc=0
- SAT 6 行 / UNSAT 3 行 / 错误态 exit 1 + `Error: Undefined type…`
- 与 vendored 构建、官方 2204 deb **三方逐行一致**，G3 四项全 PASS

证据 `third_party/souffle_official_release/official_2404_userland.json`。
**仍共享宿主内核**，只收口 userland 维度，不改写跨内核 UNVERIFIED。

## 7. 一个失败也留着

首轮在 guest 里用 `souffle -D-` 把结果输出到 stdout，没生成 `reachable.csv`，
sat/unsat 读不到行。改 `-D <绝对输出目录>` 后复跑通过——脚本参数问题，
不是二进制缺陷，如实保留在 `MEASUREMENTS.json`。

---

## 第 20 轮补记（2026-12-09 · 「四项前置全缺」已过时）

本文写作时「qemu 启动内核这半段**四项前置全缺**」在**当时成立**，原样保留。
第 20 轮自行下载后实测：腾讯镜像里有 qemu 6.2.0 jammy deb、
`linux-image-unsigned-6.8.0-155-generic`（vmlinuz）、`busybox-static`；
`/dev/kvm` 与宿主 `/boot` 内核确实仍缺，但**用 TCG + `-kernel`/`-initrd` 不需要它们**。

排障关键：qemu 用户态解包必须连 `qemu-system-common` 一起取
（内含动态模块 `accel-tcg-x86_64.so`，缺它必 abort
`accel_init_ops_interfaces: ops != NULL`）；BIOS 用 `qemu-system-data` 的
`bios-microvm.bin` + `-M microvm` 绕过。

实测 **宿主 6.6.69 → guest 6.8.0-155-generic，TCG 无 KVM，initrd /init 执行并
正常 poweroff，qemu exit=0** → 跨内核 guest 启动 PASS。
但 `regen_cross_kernel` **仍 NOT_EXECUTED**（guest 内未重生成制品、未比对字节）。
分工不变：本轮只收掉「内核维度能否启动」，不改写字节级可复现结论。
证据：`spikes/round20_self_download_evidence.json` 与 `spikes/round20_cross_kernel_boot.log`。

---

## 第 21 轮补记（2026-12-09）：工程改用 git 管理

### 为什么现在才建

前 20 轮一直靠「在历史报告末尾追加补记」来记录结论演变：第 15 轮写「qemu
四项前置全缺」，第 20 轮才在文末补「已过时」；第 19 轮写「本机能做的真清零了」，
第 20 轮再补「又说早了」。**这种做法没有权威基线、无法 diff、误改不能回滚**，
而且每轮都得靠人记住上轮改了哪些文件。建仓库后，结论演变变成 commit 历史，
`git diff` 就能回答「这一轮到底动了什么」。

### 本工作区三个必须处理的坑

| 坑 | 表现 | 处理 |
| --- | --- | --- |
| 属主不一致 | 文件是 `nobody:nogroup`，进程是 `uid=1000(box)`，git 报 `detected dubious ownership` | `git config --global --add safe.directory <REPO_ABS>   # <REPO_ABS> = 工程目录绝对路径` |
| 权限全 0o777 | virtiofs 把每个 `.py` 呈现为可执行，git 会把 213 个文件误判 mode 变更（与 ruff EXE002 同源） | **仓库级 `core.filemode=false`**，在建仓后、首次 `git add` 前设置 |
| 私钥 | `supply_chain/demo_signing_key.pem` 是本地自签名 Ed25519 私钥 | `.gitignore` 首条排除；`g6_release.py` 的 `EXCLUDE_FILES` 也排除；`test_l0_static.py` 加断言守住 |

新环境 clone/重建后需重设前两项（`~/.gitconfig` 不随仓库走）：

```bash
git config --global --add safe.directory <REPO_ABS>   # <REPO_ABS> = 工程目录绝对路径
git -C <REPO_ABS> config core.filemode false
```

### git 解决什么、不解决什么

**解决**：源码 / 文档 / 证据 JSON / 契约 / 锁文件 / vendored 官方制品的版本化；
改动可 diff、可回滚；源码树指纹有权威基线；历史结论不再靠手写补记串联。

**不解决**：
- `/tmp` 重置 —— 那是平台回收临时层，git 管不到。**真相源是
  `requirements.lock.txt`**，依赖按锁文件重装即可（已多次实测精确版本全恢复）。
  第 20 轮的下载物虽已从 `/tmp` 消失，但文件名 / 字节 / SHA-256 / URL 已落在
  `spikes/round20_self_download_evidence.json` 并入库，证据不丢。
- 宿主内核 —— 平台提供，不可升级（见下）。
- KMS / 硬件密钥、跨真实机器重生成、L5 逐项法律复核、L6 性能 —— 都不是仓库能给的。

### 边界

- 仓库范围只覆盖工程目录 `polyglotlab/`；其所在工作区根下的
  各轮对外报告与 `PolyglotLab_release.zip` 是**交付快照**，不入库（避免 26 MB
  二进制与往返报告进历史）。
- `.git/` 由 `g6_release.EXCLUDE_DIRS` 排除；`.gitignore` / `.gitattributes` /
  `.gitmodules` 由 `EXCLUDE_FILES` 排除 —— **发布制品不含任何仓库元数据**。
- `supply_chain/` 里每次收敛都会重写的清单与说明（SHA256SUMS、RELEASE.md、
  公钥等）也忽略，避免生成物与源码竞态；但**验收证据 JSON 全部入库**。
- 本轮未改求解逻辑、未动任何 Evidence Card 状态；`regen_cross_kernel` 仍
  `NOT_EXECUTED`。

### 关于「为什么不升级宿主内核」

宿主内核 `6.6.69-cube.guest...` 由平台容器运行时提供：无 root、无 `/boot` 挂载、
无 `/dev/kvm`、无 `CAP_SYS_MODULE`（不能 modprobe/kexec），seccomp 还拦 ptrace。
换内核等于改平台，**不是本工程能做的事**；而且一旦换了，前面所有「同一内核 /
同一 glibc」的本机可复现性基线全部失效。

正确解法正是本文早就定下的分工：**proot/bwrap 管 userland，qemu 管内核维度**。
第 20 轮用 TCG 起 `6.8.0-155-generic` guest（宿主 6.6.69），就是「不改宿主、
拿到不同内核数据点」的落地。剩下 `regen_cross_kernel` 缺的**不是更高版本内核**，
而是 guest 里放 Python + 依赖 + 工程源码、按锁文件重生成制品并比对字节。

### 第 21 轮收尾：门禁自己抓到的两处回归

建仓后第一次全量回归**失败 2 例**：我在 `l0_static_check.json` 的 `round21_git.repo`
里写了本机绝对路径，被 `test_no_host_absolute_paths_in_summary` 与
`test_release_zip_contains_no_host_absolute_paths` 双双抓到 —— 门禁有效，改成相对写法。

随后对制品做**全量**绝对路径扫描（既有不变式只扫 `supply_chain/` 与
`backend-references/`），又发现 `demo_runs_4/` 的 **38 个临时运行结果**被扫进制品，
内含 `/data/workspace` 路径。根因是 `EXCLUDE_DIRS` 只列了固定名字 `demo_runs`，
挡不住带编号的目录；改为 `EXCLUDE_DIR_PREFIXES = ("demo_runs",)` +
`_dir_excluded()`，并让**两处** `os.walk`（发布包收集、源码树指纹）都走同一谓词，
在 `test_release_zip_not_polluted_by_l0_caches` 补断言守住。
`spikes/` 里 3 处历史实测绝对路径按第 12 轮决定**保留不改**（那是历史证据，
不是发布供应链账本）。

两次修正后均重跑固定口径：ruff gated 0 / 完整口径 52 项 EXE002 /
mypy 0 项 24 文件，源码树指纹收敛为 `b6ff0a0e…`。

---

## 第 22 轮补记（2026-12-09）：依赖为什么不放持久层，以及怎么改

用户追问：「依赖为什么不换个位置装？为什么一定要在 `/tmp` 上装？」
——**这一问点到了真问题，但答案不是「换个目录就行」。**

### 1. 先实测，别凭感觉

| 目标 | 文件系统 | 结果 |
| --- | --- | --- |
| `pip --target` → 临时层 | overlay2（10 GB 本地盘） | `rc=0`，**22.3 s**，364 MB / 8773 文件 |
| `pip --target` → 持久层 | virtiofs（500 MB 配额） | **`rc=2`**，`[Errno 1] Operation not permitted`，22.8 s 只落 **9 个文件 / 33 KB** |

失败来自 pip 的 `shutil.copytree` 设时间戳：virtiofs **不支持 utime、不支持 hard link**。
这和第 15 轮那次归因修正完全同源（同一批散文件在 virtiofs 解包 150.2 s 且失败，
overlay2 只要 1.2 s）。另外三份运行时散装合计约 **444 MB**，持久层配额 500 MB
且已用 308 MB，**物理上也放不下**。

所以「装到持久层」不是偏好问题，是**装不动**。`/tmp` 是本地 overlay2，
当时选它是为了绕开 virtiofs 缺陷，不是随便挑的。

### 2. 但用户说得对的地方

我一直把「`requirements.lock.txt` 自足、重置后按锁文件重装能精确恢复」
当成「已经解决」，于是每轮重置都付一次 **22.3 s 联网 + pip 解析** 的代价，
还顺手把它写进报告当成「可复现性的真实验证」。这是第四次同类问题：
**能恢复 ≠ 不用恢复**。第 12 轮就写了锁文件自足，却没做离线归档。

### 3. 这轮的做法：持久层只放单文件，运行时仍放本地盘

```
持久层（仓库同级隐藏目录，仓库外）
  .polyglotlab_env/runtime.tar.zst    133 MB   ← 单个压缩归档，避开散文件缺陷
  .polyglotlab_env/RUNTIME.sha256               归档校验
  .polyglotlab_env/RUNTIME.json                 来源 / 版本 / 实测数据留痕
        ↓ tools/bootstrap_env.sh 离线解包（7.75 s）
临时层 overlay2
  polyglotlab_runtime/{deps,devtools,mypy}
```

- **归档不是新真相源**，真相源永远是 `requirements.lock.txt`（11 个锁定包 +
  ruff 0.17.6 + mypy 1.18.2）。归档只是本机缓存，**不入库、不进制品**。
- `bootstrap_env.sh` 靠相对推导定位仓库与持久层，不写死任何本机绝对路径；
  stdout 只输出 `export` 语句供 `eval` 使用，日志全走 stderr。
- 三种模式：无参数引导（运行时缺失才解包）、`--verify`、`--rebuild`。
  归档缺失或 SHA-256 不符 → **拒绝解包**，回退按锁文件 pip 重装并刷新归档。
- 实测：**7.75 s 离线恢复**，随后 ruff / mypy / `import z3, ortools, pytest` 全通过。

用法：

```bash
eval "$(sh tools/bootstrap_env.sh)"
```

### 4. 边界

- **跨机器 / 跨架构 / 换 Python 版本仍须按锁文件重装**：归档里是
  cp312 / manylinux x86_64 的 wheel，不是可移植真相源。
- git 管不到临时层回收，这轮也没让临时层不回收；改的是**回收后的恢复成本**
  （22.3 s 联网 → 7.75 s 离线），不是消灭回收本身。
- 持久层配额 500 MB，归档占 133 MB；若连归档也丢，兜底联网重装仍可用。
- 运行时位置变化**不改制品**：第 12 轮 A/F/G 组已证明换依赖路径 SAME，
  本轮再用「归档恢复」与「pip 直装」各生成一次制品实测比对（见
  `spikes/round22_env_bootstrap.json`）。
- 求解逻辑、Evidence Card、L5、`regen_cross_kernel`、L6 性能结论全部未变。

### 5. 关于「为什么不升级内核」

上一轮已答：宿主内核由平台运行时提供，无 root / 无 `/boot` / 无 `/dev/kvm` /
无 `CAP_SYS_MODULE`，且换内核会让所有「同一内核」的可复现性基线失效。
正确解法仍是本文的分工：**userland 用 proot/bwrap，内核维度用 qemu**；
第 20 轮 TCG 起 6.8 guest 就是落地。本轮不涉及内核。

### 第 22 轮收尾：第二次重置暴露的遗漏（git 全局配置）

收尾提交时环境**又重置了一次**，这次连 `~/.gitconfig` 都没了：
`safe.directory` 丢失，`git status` 直接报 `detected dubious ownership`；
而仓库级 `core.filemode=false` 因为在 `.git/config` 里，随持久层保住了。

**归档解决了依赖，却漏了 HOME 里的 git 全局配置**——两者都是临时层。
已在 `bootstrap_env.sh` 加幂等 `restore_git_config()`：
先查 `git config --global --get-all safe.directory` 是否已有该仓库，没有才 `--add`，
并兜底设 `core.filemode false`。实测**完整重置（删运行时 + 删 HOME 配置）后
一条命令 9.0 s 全恢复**：`git status` 可用、safe.directory 条目数为 1（重复执行不累积）、
ruff / mypy 固定口径照常通过。

这也再次说明本轮边界：归档与 git 都**不消灭重置**，只是把恢复成本压到一次离线解包。

---

## 第 22 轮收尾补记：全量回归出现 Soufflé flaky（环境级，非代码回归）

### 事实链（全部实测，不掩盖）

| 项 | 结果 |
| --- | --- |
| 重置前同一份 `src/` 的全量回归 | **228 passed**（`r22z_final.log`） |
| 重置后补跑全量 | 6 例失败，全是 Soufflé 路径：4 样例中 2 个、3 个 `reach_compare`、100 seed 差分 |
| 失败形态 | `statuses: ["SAT", "TIMEOUT"]`；**TIMEOUT 绝不推断成 UNSAT 的纪律仍然生效**，没有错误结论，只有验收未完成 |
| `git diff --name-only` | **未碰 `src/`** —— 求解逻辑一行未改 |
| `souffle --version` | 555–574 ms |
| `souffle -D- prog.dl`（真实执行路径） | **2773 / 3438 / 4526 ms** ×3 |
| 单个样例连续 5 次 | 25.2 / 26.0 / 26.5 / 27.5 / 30.6 s，**3 失败 2 通过** |
| `test_reachability.py` 子集连续 3 次 | 前两次均 400 s 超时，29 dots 后卡在 100-seed 测试 |

### 根因

Worker 默认预算 `timeout_ms=5000`。Soufflé 走「独立 Python Worker 进程 →
`tempfile.TemporaryDirectory` → fork `souffle -D-` → mcpp 预处理 → 编译 →
JSONL 回传」整条链；重置后光是 `souffle -D-` 本身就吃掉 2.8–4.5 s，
加上 Worker 启动、psutil 采样、进程组收割宽限与 `communicate(timeout=2.0)`，
5 s 预算在负载抖动时不够，于是稳定地偶发 TIMEOUT。

**这是环境性能退化 + 冷启动预算过紧，不是第 22 轮代码回归。** 证据：
同一份 `src/` 在重置前 228 全绿；二进制、锁文件、`LD_LIBRARY_PATH`
与 `third_party/` 制品都在持久层未变；单独 `--version` 反而很快，
只有真正编译 Datalog 的路径变慢。

### 为什么不顺手把预算调大就交差

`test_worker.py` / `test_reachability.py` / `test_polyglotlab.py` 有
**多组专门验证 TIMEOUT 语义与进程组收割的用例**（`timeout_ms=0`、
`timeout_ms=400` 等）。放宽默认预算会改变契约语义、可能让故障注入测试失真；
本版按基线四「门槛未过就延长周期、不压缩验收」，**不改契约、不改求解器**，
把这一项如实挂起，等下一轮单独做「冷启动预算与故障注入解耦」再动。

### 挂起项的准确表述

`FLKY_SOUFFLE_COLD_START_BUDGET`：需要一个既覆盖真实冷启动开销、
又不削弱 TIMEOUT 故障注入的预算方案（例如把预算与超时注入显式分离），
然后重跑全量回归至绿。**当前最后一次全量回归未通过**，不得写成 228 passed。

其余不变：`regen_cross_kernel=NOT_EXECUTED`、L5 UNVERIFIED、正式发布信任链、
TUI/DSL 的 G4–G6、L6 性能结论、SQLite `JSONL_FALLBACK`。

---

## 第 23 轮补记（2026-12-09）：上一轮的判断错了， flaky 已定位并修掉

### 先纠正一处错误

第 22 轮收尾写：「放宽默认预算会改变契约语义、可能让故障注入测试失真」，
据此把 flaky 挂起。**这句没有核实过，是错的**：

- `grep -rn "RunConfig(" tests/*.py` 实测：所有 TIMEOUT 故障注入用例
  **都显式传** `timeout_ms=0` / `400` / `2000`；`RunConfig()` 默认值只用于正常求解
- `docs/问题契约*.md` 与 `docs/contracts/*.json` 里**没有任何** 5000 / 预算数值规定
- 改默认预算数值 ≠ 改 TIMEOUT 映射规则

把「没核实就挂起」当成谨慎，其实是没把问题办完。

### 真因：virtiofs 小文件 I/O 抖动 + 预算余量太薄

| 实测 | 数值 |
| --- | --- |
| virtiofs 20 个小文件写+删 | **6,549 ms**（约 325 ms/个） |
| Worker（Soufflé）单次端到端 | **2.0–2.2 s** |
| 其中 `souffle -D-` 本体（正确 facts） | 32–40 ms |
| Worker `echo`（无 souffle） | 455 ms |
| 干净环境连续 30 次 | 首 10 均值 2.19 s、后 10 均值 2.03 s、最大 3.29 s，线程数恒为 1（无泄漏） |
| 原默认预算 | 5,000 ms → **只剩 2.8 s 余量** |

100-seed 差分连跑约 200 次 Worker 调用，只要撞上一次 virtiofs 抖动就越线，
得到 `statuses=["SAT","TIMEOUT"]`。**状态纪律没错**（TIMEOUT 没被推断成 UNSAT），
但验收被中断。干净环境下 30 次连跑全 COMPLETED，所以是抖出来的，不是代码回归。

### 修法（最小改动，不改任何映射规则）

- 新增 `DEFAULT_TIMEOUT_MS = 15000`，`RunConfig` 与 `cli.py` **五处** argparse
  共用该常量；`runner.py` 默认值同步
- 只放宽**默认预算数值**；`TIMEOUT 绝不推断为 UNSAT`、进程组 SIGTERM→SIGKILL
  收割、Evidence Gate、差分可比性判定**一字未动**
- `tests/test_worker.py` 追加 2 例守住：默认预算含冷启动余量、故障注入显式传参
  与默认值解耦、CLI 不得残留写死 `5000`、改预算后 TIMEOUT 仍不可判定
- Z3 / OR-Tools / DFS 的默认求解上限随之同步，正常用例仍远快于上限；
  本版依旧不发布任何性能结论

### 关于「为什么不把运行时装到持久层，不就不会重置」

**理论上对，这个文件系统上物理不可行**，三个实测数字：

1. `pip --target` 直接装持久层 → `rc=2 [Errno 1] Operation not permitted`
   （virtiofs 不支持 utime / hard link），22.8 s 只落 9 个文件
2. 从归档散装解到持久层 → **5 分钟未完成**（overlay2 同操作 4–8 s）；
   按 325 ms/文件推算 8773 文件约需 47 分钟
3. 持久层配额 500 MB，已用 314 MB、**可用 187 MB**；三份运行时散装约 **444 MB**

而且重置清的不止 `/tmp`：`~/.gitconfig` 也会清（第 22 轮实测，
`git status` 报 dubious ownership）。所以「不装 /tmp 就不重置」这个前提本身不成立。

**真正该做的是让重置不再影响工程**，这轮做成了实证：
持久层只放单个 133 MB 归档（不随重置消失）→ `bootstrap_env.sh` 离线解包到
overlay2 本地盘 + 幂等恢复 git 配置 → 一条命令约 9 s 全恢复。
本轮在**模拟完整重置（删运行时 + 删 HOME 配置）之后**再跑全量回归，
用「重置后仍能一次跑绿」证明重置已不构成障碍。

分工不变且写死：**持久层管「不丢」，本地盘管「跑得快」**。
强行把运行时塞进 virtiofs，只会把 2 s 的 Worker 变成几十秒，
让 5 s 预算的问题更严重。
