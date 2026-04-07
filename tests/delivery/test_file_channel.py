from pathlib import Path

import pytest

from reportpilot.core.errors import DeliveryError
from reportpilot.features.delivery import DeliveryPayload
from reportpilot.features.delivery.channels.file import FileChannel


def payload(slug: str = "acme", month: str = "2026-11") -> DeliveryPayload:
    return DeliveryPayload(1, slug, month, "subject", "# md", "<p>html</p>", None)


def test_a_symlink_cannot_lead_outside_the_output_directory(tmp_path: Path) -> None:
    root = tmp_path / "out"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "acme").symlink_to(outside)
    # The slug is valid, but its resolved location is not inside the root
    with pytest.raises(DeliveryError, match="escapes"):
        FileChannel(root).send(payload())
    assert list(outside.iterdir()) == []
