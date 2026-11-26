"""Writes the OpenAPI document the frontend client is generated from."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402

target = Path(sys.argv[1])
target.write_text(json.dumps(app.openapi(), indent=2), encoding="utf-8")
print(f"Wrote {target}")
