"""Dataset Manifest（45.1）：10 个必需字段，缺一即拒绝。"""
from __future__ import annotations

REQUIRED_FIELDS = (
    "dataset_id", "version", "source_url", "source_name", "license_expression",
    "downloaded_at", "snapshot_date", "content_hash", "preprocessing_version",
    "split_manifest",
)
RECOMMENDED_FIELDS = ("citation", "attribution", "known_limitations")


def dataset_manifest(**fields: object) -> dict:
    missing = [k for k in REQUIRED_FIELDS if k not in fields or fields[k] in (None, "")]
    if missing:
        return {"status": "FAIL", "reason": "INCOMPLETE_MANIFEST",
                "missing": missing, "required": list(REQUIRED_FIELDS)}
    if fields["license_expression"] == "UNKNOWN":
        return {"status": "FAIL", "reason": "LICENSE_UNKNOWN_NOT_ALLOWED",
                "note": "来源不明、许可证不清的组件不得进入正式发布包（45.2）"}
    return {"status": "PASS", "schema": "polyglotlab-dataset-manifest/1.0",
            "fields": {k: fields[k] for k in REQUIRED_FIELDS},
            "recommended_missing": [k for k in RECOMMENDED_FIELDS if k not in fields],
            "honest_boundary": "split_manifest 必须含 train/dev/test/hidden 划分与随机种子"}
