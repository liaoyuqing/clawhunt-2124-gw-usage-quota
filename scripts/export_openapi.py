"""导出 OpenAPI 文档到 docs/openapi.json（离线生成，不连库）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def main() -> int:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        redis_url=None,
        redis_key_prefix="gw:usage:",
        max_range_days=92,
        default_window_days=30,
        role_header="X-GW-Roles",
        allow_counter_fallback=True,
        scope_by_org=False,
    )
    application = create_app(settings=settings)
    schema = application.openapi()
    out_path = ROOT / "docs" / "openapi.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    paths = sorted(schema.get("paths", {}).keys())
    print("wrote " + str(out_path))
    print("openapi=" + str(schema.get("openapi")))
    print("path_count=" + str(len(paths)))
    for item in paths:
        print("  " + item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())