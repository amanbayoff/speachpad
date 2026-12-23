"""Download the Silero VAD network into the source tree. It is not kept in git."""

import hashlib
import io
import urllib.request
import zipfile
from pathlib import Path

URL = "https://files.pythonhosted.org/packages/45/e4/5b8e7edbd7dd64c56a5f2b6794cef3479a9cf6953cd369386a94e5a45f21/silero_vad-6.3-py3-none-any.whl"
MEMBER = "silero_vad/data/silero_vad.onnx"
CHECKSUM = "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31"

if __name__ == "__main__":
    target = Path(__file__).parents[1] / "speechpad/assets/silero_vad.onnx"
    if not target.exists():
        with urllib.request.urlopen(URL, timeout=60) as answer:
            data = zipfile.ZipFile(io.BytesIO(answer.read())).read(MEMBER)
        if hashlib.sha256(data).hexdigest() != CHECKSUM:
            raise SystemExit("Checksum of the VAD network does not match")
        target.write_bytes(data)
    print(target, target.stat().st_size)
