# 第 80 轮：GPU 实验镜像（固定依赖版本，构建一次可复跑）
FROM python:3.12-slim

# 与宿主 spike 完全一致的 GPU 计算栈（版本钉死＝宿主 venv 实测版本）
RUN pip install --no-cache-dir \
      "cupy-cuda12x==14.3.0" \
      "nvidia-cuda-runtime-cu12==12.9.79" \
      "nvidia-cublas-cu12==12.9.3.13" \
      "nvidia-curand-cu12==10.3.10.19"

WORKDIR /exp
