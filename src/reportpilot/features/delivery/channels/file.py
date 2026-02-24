import re
from pathlib import Path

from reportpilot.core.errors import DeliveryError
from reportpilot.features.delivery.ports import DeliveryPayload, DeliveryResult

_SAFE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_MONTH = re.compile(r"^\d{4}-\d{2}$")


class FileChannel:
    name = "file"

    def __init__(self, output_dir: Path) -> None:
        self._root = output_dir.resolve()

    def send(self, payload: DeliveryPayload) -> DeliveryResult:
        # First line of defence: only plain slug and month shapes are accepted
        if not _SAFE.match(payload.client_slug) or not _MONTH.match(payload.month):
            raise DeliveryError("unsafe client slug or month for a file path")
        # Second line: the resolved folder must still be inside the output root
        folder = (self._root / payload.client_slug).resolve()
        if self._root not in folder.parents:
            raise DeliveryError("output path escapes the output directory")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            md_path = folder / f"{payload.month}.md"
            md_path.write_text(payload.markdown, encoding="utf-8")
            (folder / f"{payload.month}.html").write_text(payload.html, encoding="utf-8")
        except OSError as exc:
            raise DeliveryError(f"could not write report files: {exc}") from exc
        return DeliveryResult(self.name, "sent", target=str(md_path))
