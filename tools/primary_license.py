"""第 38 轮：主项目协议 AGPL-3.0 的确定性声明与校验。

原始约束「协议使用AGPL-3.0」。SPDX 3.0 起 `AGPL-3.0` 已弃用，GNU 官方要求
明确写 `-only` 或 `-or-later`；原始要求未说明「或任何更新版本」，故取最小授权
`AGPL-3.0-only`。本工具只做**事实转录与文本交叉验证**，不出具法律意见，
也不对第三方组件重新许可。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LICENSE = ROOT / "LICENSE"
OUT = ROOT / "supply_chain" / "primary_license.json"

SPDX = "AGPL-3.0-only"
NOT_SELECTED = ("AGPL-3.0-or-later",)
SOURCE_URL = ("https://raw.githubusercontent.com/spdx/license-list-data/"
              "main/text/AGPL-3.0-only.txt")
GNU_URL = "https://www.gnu.org/licenses/agpl-3.0.html"
SPDX_DEPRECATION_URL = "https://spdx.org/licenses/AGPL-3.0"
GNU_IDENTIFIER_GUIDE_URL = "https://www.gnu.org/licenses/identify-licenses-clearly.html"

GNU_S13 = ("Notwithstanding any other provision of this License, if you modify the "
 "Program, your modified version must prominently offer all users interacting with "
 "it remotely through a computer network (if your version supports such interaction) "
 "an opportunity to receive the Corresponding Source of your version by providing "
 "access to the Corresponding Source from a network server at no charge, through "
 "some standard or customary means of facilitating copying of software. This "
 "Corresponding Source shall include the Corresponding Source for any work covered "
 "by version 3 of the GNU General Public License that is incorporated pursuant to "
 "the following paragraph.")


def _norm(s: str) -> str:
    return " ".join(s.split())


def verify() -> dict:
    """返回结构化校验结果；任何异常都变成明确 FAIL，不崩溃、不静默。"""
    try:
        raw = LICENSE.read_bytes()
        text = raw.decode("utf-8")
        checks = {
            "title": "GNU AFFERO GENERAL PUBLIC LICENSE" in text,
            "version_line": "Version 3, 19 November 2007" in text,
            "section_13_heading": "13. Remote Network Interaction" in text,
            "section_13_matches_gnu_official": _norm(GNU_S13) in _norm(text),
            "no_or_later_election": "or any later version" not in text.split(
                "14. Revised Versions of this License")[0].replace(
                    "If the Program specifies that", ""),
        }
        bad = [k for k, v in checks.items() if not v]
        return {"status": "PASS" if not bad else "FAIL", "checks": checks,
                "failed_checks": bad,
                "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    except (OSError, UnicodeError) as exc:
        return {"status": "FAIL", "reason": f"LICENSE_UNREADABLE {exc!r}"}


def build() -> dict:
    v = verify()
    if v["status"] != "PASS":
        raise ValueError(f"LICENSE 校验未通过：{v}")
    return {
        "schema": "polyglotlab-primary-license/1.0",
        "generated_by": "tools/primary_license.py",
        "trigger": "第 38 轮背景：「协议使用AGPL-3.0」",
        "user_input": "AGPL-3.0",
        "spdx_expression": SPDX,
        "identifier_resolution": {
            "rule": "SPDX License List 3.0 起 `AGPL-3.0` 已弃用；GNU 官方要求"
                    "明确写 `AGPL-3.0-only` 或 `AGPL-3.0-or-later`",
            "decision": "原始要求未指定「或任何更新版本」，取最小授权 AGPL-3.0-only",
            "not_selected": list(NOT_SELECTED),
            "switch": "若需 or-later，改 tools/primary_license.py 的 SPDX 常量"
                      "并同步 LICENSE 附录的授权声明，重跑本工具与全量完成",
            "sources": [SPDX_DEPRECATION_URL, GNU_IDENTIFIER_GUIDE_URL],
        },
        "license_text": {
            "file": "LICENSE", "sha256": v["sha256"], "bytes": v["bytes"],
            "source_url": SOURCE_URL,
            "source_note": "SPDX license-list-data 官方仓库的 AGPL-3.0-only 文本；"
                           "gnu.org 的 .txt 直链在本沙盒返回 403，故改用其 HTML "
                           "页面做 §13 原文交叉验证",
            "cross_check_url": GNU_URL,
            "cross_check_result": v["checks"],
        },
        "scope": {
            "applies_to": ["本工程自研的 src/ 源码", "tools/ 脚本", "tests/ 测试",
                           "docs/ 与 README 等自撰文档", "examples/ 自造算例"],
            "does_not_apply_to": [
                ("32 个锁定 Python 第三方组件（各自维护者声明见 "
                 "supply_chain/license_evidence.json）"),
                "third_party/ 下归档的 40 份上游 LICENSE 原文",
                "随包分发的 OR-Tools / OpenTUI / SCIP / z3 / Soufflé 等二进制",
                "6 个官方 deb/rpm 包",
            ],
            "no_relicensing": "本声明不改变、不覆盖、不重新许可任何第三方组件的"
                              "既有许可证；第三方许可保持原样",
        },
        "legal_opinion": "NOT_RENDERED",
        "compatibility_assessment": "NOT_RENDERED",
        "distribution": "PUBLIC_SOURCE_RELEASE",
        "section_13_notice": "AGPL-3.0 §13：若修改本程序并通过计算机网络与用户"
                            "交互，须向这些用户免费提供修改版 Corresponding Source。"
                            "本仓库公开提供可修改源码；"
                            "若运营方将修改版作为网络服务提供，须按 §13 向交互用户提供 Corresponding Source。"
                            "此处为条款事实转录，非合规结论。",
        "not_claimed": [
            "不对任何第三方组件做许可证兼容性判定",
            "不写「合规 / 不合规 / 可分发」等法律结论",
            "不把 AGPL-3.0-only 覆盖到 vendored 二进制或第三方 wheel",
            "不把公开源码发行等同于已完成网络服务部署审计",
            "不声称任何部署方已履行 §13 的网络服务义务",
        ],
    }


def main() -> int:
    d = build()
    payload = json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    OUT.write_bytes(payload.encode("utf-8"))  # 第84轮：固定 LF，跨平台字节确定
    print(json.dumps({"status": "OK", "spdx": d["spdx_expression"],
                      "sha256": d["license_text"]["sha256"][:16],
                      "legal_opinion": d["legal_opinion"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
