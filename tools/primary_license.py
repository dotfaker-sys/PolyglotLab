"""主项目协议 MITNC-1.0 的确定性声明与校验。

权利人 2026-12-21 指定改用上游仓库 the-shop/mitnc 的
「MIT + NO CLAUDE License (MITNC-1.0)」。本工具只做原文来源转录、
哈希校验与必含条款检查，不出具法律意见，也不对第三方组件重新许可。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LICENSE = ROOT / "LICENSE"
OUT = ROOT / "supply_chain" / "primary_license.json"

SPDX = "LicenseRef-MITNC-1.0"
NOT_SELECTED = ()
SOURCE_URL = "https://raw.githubusercontent.com/the-shop/mitnc/main/LICENSE"


def _norm(s: str) -> str:
    return " ".join(s.split())


def verify() -> dict:
    """返回结构化校验结果；任何异常都变成明确 FAIL，不崩溃、不静默。"""
    try:
        raw = LICENSE.read_bytes()
        text = raw.decode("utf-8")
        checks = {
            "title": "MIT + NO CLAUDE License (MITNC-1.0)" in text,
            "spdx_identifier": "SPDX-License-Identifier: LicenseRef-MITNC-1.0" in text,
            "notice_flow_down": "1. NOTICE AND FLOW-DOWN." in text,
            "no_claude_exclusion": "2. NO CLAUDE EXCLUSION AND RESERVATION OF RIGHTS." in text,
            "excluded_party_anthropic": 'Anthropic, PBC' in text,
            "no_pass_through": "No Pass-Through; Independent Users." in text,
            "termination_and_severability": "Termination and Severability." in text,
            "disclaimer": 'THE WORK IS PROVIDED "AS IS"' in text,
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
        "trigger": "用户 2026-12-21 指定：https://github.com/the-shop/mitnc",
        "user_input": "https://github.com/the-shop/mitnc",
        "spdx_expression": SPDX,
        "identifier_resolution": {
            "rule": "GitHub 返回 license.spdx_id=NOASSERTION；以 MITNC-1.0 文件"
                    "内的 SPDX-License-Identifier 为准",
            "decision": "上游 License 字段为 NOASSERTION；主项目改用上游仓库"
                        "LICENSE 原文的 SPDX-License-Identifier "
                        "LicenseRef-MITNC-1.0",
            "not_selected": list(NOT_SELECTED),
            "switch": "如需更换许可证，权利人明确指定后修改 tools/primary_license.py"
                      "常量与 LICENSE 全文，重跑本工具与全量验证",
            "sources": [SOURCE_URL, "https://github.com/the-shop/mitnc"],
        },
        "license_text": {
            "file": "LICENSE", "sha256": v["sha256"], "bytes": v["bytes"],
            "source_url": SOURCE_URL,
            "source_note": "上游仓库 the-shop/mitnc/main 的 LICENSE 原文；"
                           "GitHub 官方 license 字段为 NOASSERTION",
            "cross_check_url": SOURCE_URL,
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
        "license_terms_notice": "MITNC-1.0 第 2 条明确不向 Anthropic, PBC 及其"
                                "关联方/受控系统授予任何权利，且许可不得转授给"
                                " Excluded Party。此为原文条款转录，非法律意见。",
        "not_claimed": [
            "不对任何第三方组件做许可证兼容性判定",
            "不写「合规 / 不合规 / 可分发」等法律结论",
            "不把 LicenseRef-MITNC-1.0 覆盖到 vendored 二进制或第三方 wheel",
            "不把公开源码发行等同于已完成网络服务部署审计",
            "不声称已完成 Excluded Party 行为审计或转授合规判断",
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
