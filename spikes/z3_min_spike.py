"""G3 最小验证：只验证安装、导入、建模、运行、读取结果与错误状态。

命令：PYTHONPATH=src python spikes/z3_min_spike.py
输出为真实运行结果，不得编造 PASS。
"""
import json

RESULT = {"spike": "z3-basic-model"}


def main() -> int:
    try:
        import z3
        RESULT["import"] = "PASS"
        RESULT["core_version"] = z3.get_version_string()
        from importlib.metadata import version
        RESULT["package_version"] = version("z3-solver")

        s = z3.Solver()
        x, y = z3.Ints("x y")
        s.add(x > 0, y > 0, x + y == 5, z3.Distinct(x, y))
        r = s.check()
        RESULT["sat_case"] = str(r)
        if r == z3.sat:
            m = s.model()
            RESULT["model"] = {str(d): m[d].as_long() for d in m.decls()}

        s2 = z3.Solver()
        a = z3.Int("a")
        s2.add(a > 0, a < 0)
        RESULT["unsat_case"] = str(s2.check())

        s3 = z3.Solver()
        s3.set("timeout", 1)
        q = z3.Int("q")
        s3.add(q * q == 2)
        RESULT["unknown_case"] = str(s3.check())
        RESULT["reason_unknown"] = s3.reason_unknown()
        RESULT["status"] = "PASS"
    except Exception as exc:  # noqa: BLE001 - 容错降级：后端/证据不可用时返回明确状态而非崩溃（8.3 证据门禁约定）
        RESULT["status"] = "FAIL"
        RESULT["error"] = repr(exc)
        print(json.dumps(RESULT, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(RESULT, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
