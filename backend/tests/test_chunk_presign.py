import re
import urllib.parse
from pathlib import Path

from app.core import storage
from app.services.recording_service import CHUNK_CONTENT_TYPE

MOBILE_RUNNER = Path(__file__).resolve().parents[2] / "mobile/src/features/recording/useUploadRunner.ts"


def test_chunk_url_signs_only_content_type_and_host():
    # Every signed header is one the phone must send byte-for-byte. Content-Type is the only one it controls,
    # so a checksum or Content-Length in this list would make every upload fail with SignatureDoesNotMatch.
    url = storage.presign_put("meetings/m/u/chunk_0.aac", content_type=CHUNK_CONTENT_TYPE, expires_in=900)
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)

    assert query["X-Amz-SignedHeaders"] == ["content-type;host"]


def test_mobile_sends_the_content_type_the_backend_signs():
    source = MOBILE_RUNNER.read_text(encoding="utf-8")
    declared = re.search(r'const CHUNK_CONTENT_TYPE = "([^"]+)"', source)

    assert declared and declared.group(1) == CHUNK_CONTENT_TYPE
    assert '"Content-Type": CHUNK_CONTENT_TYPE' in source
    assert "FileSystemUploadType.BINARY_CONTENT" in source
