# 第八十至八十一轮：OCI 容器内 GPU 与跨域领域模板报告

日期：2026-12-18　范围：80（OCI 镜像 GPU）→ 81（材料/生信/金融模板）

## 一、第 80 轮：容器内 GPU（OCI 路线打通）

**做了什么**

- 取得项目授权后，备份并修改 Docker Desktop 配置（`IntegratedWslDistros: ["Ubuntu"]`），
  重启 Desktop → WSL 集成生效；
- 构建钉版本镜像（基础 `python:3.12-slim` + `cupy-cuda12x==14.3.0` +
  CUDA 12.9 pip 库，与宿主 venv 完全同版本）；
- 容器内（断网）与宿主跑同一 f32 2048² 矩阵乘，**结果 SHA-256 逐位一致**。

**证据**：`spikes/round80_oci_gpu_result.json`（image id、基础镜像 digest、
Dockerfile sha256、两侧 sha256、设备名）。

**边界**

- 容器与宿主共用宿主驱动（WSL 直通）；跨驱动只承诺容差级；
- GPU 显存/算力配额未实现（`--gpus all` 全量透传）；
- Apptainer 路线保留为备选（镜像层下载被网络中断，非方案问题）。

## 二、第 81 轮：三个领域模板

| 领域 | 实验 | 判据 | 结果 |
|---|---|---|---|
| 材料 | 二维 Lennard-Jones NVE（velocity Verlet，2000 步） | 能量漂移相对量 <1e-3；两次位置指纹位级一致 | REPRODUCED |
| 生信 | k-mer 计数 + GC 含量（固定序列） | 两次计数指纹一致；GC 与独立公式误差 <1e-12 | REPRODUCED |
| 金融 | 蒙特卡洛欧式看涨 vs Black–Scholes | 固定种子两次位级一致；\|MC−BS\| ≤ 4·SE；换种子价位不同 | REPRODUCED |

统一由 Snakemake 编排，A/B 两次独立运行。问题如实记录：材料模板首版力符号反了
（排斥写成吸引，能量漂移 3e50）且晶格间距落在强排斥区，修正后通过。

**证据**：`spikes/round81_domain_templates_result.json`。

## 三、限制与边界

- 三个模板是"小规模、可复跑样例"，不是各领域全量流程（无真实数据集、无论文级仓库）；
- GPU 配额、多卡、跨驱动、材料商业求解器（VASP 等）均未覆盖；
- OCI 镜像构建依赖当时可用的基础镜像 digest，长期复现需固定 digest 并自建 registry 缓存。
