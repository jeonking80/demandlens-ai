"""원본 데이터(UCI Online Retail, CC BY 4.0)를 내려받아 data/raw에 둔다.

실행: python scripts/fetch_data.py  (Python 3.11 이상, 추가 설치 없음)
"""

import hashlib
import io
import os
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://archive.ics.uci.edu/static/public/352/online+retail.zip"
SHA256 = "43465a06f2ccf7c8b5bd2892bc7defb52f97487934fe93b16ae4c3936424676d"
TARGET = Path(__file__).resolve().parent.parent / "data" / "raw" / "online_retail.xlsx"


def is_original(content: bytes) -> bool:
    return hashlib.sha256(content).hexdigest() == SHA256


def main() -> int:
    if TARGET.exists():
        if is_original(TARGET.read_bytes()):
            print(f"이미 있음: {TARGET.name} (SHA-256 일치)")
            return 0
        print(f"{TARGET}의 내용이 원본과 다릅니다. 확인한 뒤 직접 지우고 다시 실행하세요.", file=sys.stderr)
        return 1

    with urllib.request.urlopen(URL, timeout=120) as response:
        archive = zipfile.ZipFile(io.BytesIO(response.read()))
    content = archive.read("Online Retail.xlsx")
    if not is_original(content):
        print("내려받은 파일의 SHA-256이 다릅니다. 저장하지 않았습니다.", file=sys.stderr)
        return 1

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    partial = TARGET.with_suffix(".part")
    partial.write_bytes(content)
    os.replace(partial, TARGET)  # 쓰다가 멈춘 파일이 남지 않게 한다
    print(f"저장함: {TARGET.name} ({len(content):,}바이트, SHA-256 일치)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
