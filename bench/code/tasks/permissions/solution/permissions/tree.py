"""The tree of folders."""

from .errors import PolicyError

ROOT = "/"


def above(path):
    """The folder that a folder is in; None for the root."""
    if path == ROOT:
        return None
    return path.rpartition("/")[0] or ROOT


class Tree:
    def __init__(self):
        self._paths = {ROOT}

    def __iter__(self):
        return iter(sorted(self._paths, key=lambda path: path.rstrip("/").split("/")))

    def check(self, path):
        if path not in self._paths:
            raise PolicyError(f"no folder {path!r}")

    def add(self, path):
        self._check_new(path)
        self._paths.add(path)

    def way_up(self, path):
        """The folder, the one above it, and so on up to the root."""
        self.check(path)
        while path is not None:
            yield path
            path = above(path)

    def move(self, path, new_path):
        """Moves a folder; returns the new path of every folder that has one, by the old."""
        self.check(path)
        if path == ROOT:
            raise PolicyError("the root stays where it is")
        if new_path.startswith(path + "/"):
            raise PolicyError(f"{new_path} is inside {path}")
        self._check_new(new_path)
        moved = {
            old: new_path + old[len(path):]
            for old in self._paths
            if old == path or old.startswith(path + "/")
        }
        self._paths = {moved.get(old, old) for old in self._paths}
        return moved

    def _check_new(self, path):
        if path in self._paths:
            raise PolicyError(f"{path} exists")
        if not path.startswith("/") or path.endswith("/"):
            raise PolicyError(f"{path!r} is not a path")
        self.check(above(path))
