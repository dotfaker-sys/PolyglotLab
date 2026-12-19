import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

# 第 84 轮：非 Linux 上显式跳过"Linux 证据链/发布链/内置 ELF 后端"模块。
# 原则：跨平台 job 验证 Python 层可用；下列模块断言的是 Linux 专属事实
# （vendored ELF 执行、/proc、rlimit、L6 宿主清单、P0 内核预检、发布链），
# 在非 Linux 上按设计不成立——显式 skip 并写明理由，不伪装通过。
import pytest

NON_LINUX_SKIP_MODULES = {
    "test_round50_drat.py": "DRAT 机检依赖 vendored Linux ELF（drat-trim/cadical）",
    "test_round53_rpc_corroboration.py": "佐证链依赖 cadical（Linux ELF）",
    "test_round54_rpc_corroboration_budget.py": "佐证预算依赖 cadical（Linux ELF）",
    "test_round58.py": "基准真值依赖内置后端（Linux ELF）",
    "test_l5_inputs.py": "L5 输入清单是 Linux 宿主证据",
    "test_round39.py": "bootstrap 导出运行时是 Linux 定位流程",
    "test_lark_token_spike.py": "Lark 试点回放脚本为 POSIX shell 流程",
    "test_round35.py": "干净树重放/L6 清单是 Linux 发布链证据",
    "test_round40.py": "L3 CLI 动作依赖 soup/souffle 等 Linux 后端",
    "test_round41.py": "L3 CLI 动作与故障演练依赖 Linux 设备/rlimit",
    "test_round33.py": "L3 CLI 冒烟依赖 Linux 后端",
    "test_g6_release.py": "发布链（g6）预检依赖 Linux 内核能力",
    "test_round42.py": "L6 宿主清单稳定性是 Linux 证据合同",
    "test_round38.py": "primary_license 工具链依赖 Linux 路径/换行合同",
    "test_round63_scanoss.py": "假 CLI 以 POSIX 脚本注入；Windows 下真实产品走 pip 安装的 .exe",
}


def pytest_collection_modifyitems(config, items):
    if sys.platform == "linux":
        return
    marker = pytest.mark.skip(
        reason="非 Linux：该模块断言 Linux 专属事实（理由见 tests/conftest.py）")
    for item in items:
        mod = getattr(item, "module", None)
        name = getattr(mod, "__file__", "") or ""
        base = name.replace("\\", "/").rsplit("/", 1)[-1]
        if base in NON_LINUX_SKIP_MODULES:
            item.add_marker(marker)
