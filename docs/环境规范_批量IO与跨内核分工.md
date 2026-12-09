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
