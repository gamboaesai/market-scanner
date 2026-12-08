import os
import tempfile
from pathlib import Path


def atomic_csv(df, destination):
    destination = Path(destination)
    destination.parent.mkdir(
        parents=True, exist_ok=True
    )

    fd, temporary = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent
    )

    os.close(fd)

    try:
        df.to_csv(temporary, index=False)
        os.replace(temporary, destination)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
