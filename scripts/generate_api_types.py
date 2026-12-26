"""백엔드의 OpenAPI 문서에서 화면이 쓰는 API 타입(frontend/lib/api-types.ts)을 만든다.

API를 바꾼 뒤 실행한다. Docker와 Node.js가 필요하다. CI는 결과가 저장소와 다르면 실패한다.
"""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "frontend" / "lib" / "api-types.ts"
EXPORT = "import json; from app.main import app; print('OPENAPI' + json.dumps(app.openapi()))"

npx = shutil.which("npx")
if npx is None:
    raise SystemExit("npx를 찾을 수 없습니다. Node.js를 설치한 뒤 다시 실행하세요.")

exported = subprocess.run(
    ["docker", "compose", "--project-directory", str(ROOT), "run", "--rm", "--no-deps", "-T", "backend",
     "python", "-c", EXPORT],
    check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout
document = exported.split("OPENAPI", 1)[1]

# 이 도구는 TypeScript 5가 필요하고 화면은 7을 쓰므로 프로젝트에 설치하지 않고 따로 받아 실행한다.
generated = subprocess.run(
    [npx, "--yes", "-p", "openapi-typescript@7.13.0", "-p", "typescript@5.9.3", "openapi-typescript"],
    check=True, input=document, stdout=subprocess.PIPE, encoding="utf-8").stdout
TARGET.write_text(generated, encoding="utf-8", newline="\n")
print(f"{TARGET.relative_to(ROOT)}: {len(generated.splitlines())}줄")
