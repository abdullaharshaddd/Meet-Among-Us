"""Receives the chunk files the phone sends from the recording spike screen.

    python scripts/spike_receiver.py

Files land in scripts/spike_out/. The phone and the laptop must be on the same Wi-Fi.
"""

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PORT = 8765
output_folder = Path(__file__).resolve().parent / "spike_out"


class Receiver(BaseHTTPRequestHandler):
    def do_PUT(self):
        file_name = Path(self.path).name
        body = self.rfile.read(int(self.headers["Content-Length"]))

        (output_folder / file_name).write_bytes(body)
        print(f"saved {file_name} ({len(body)} bytes)")

        self.send_response(200)
        self.end_headers()


output_folder.mkdir(exist_ok=True)

for old_file in output_folder.iterdir():
    old_file.unlink()

print(f"Listening on port {PORT}. Saving to {output_folder}")
HTTPServer(("0.0.0.0", PORT), Receiver).serve_forever()
