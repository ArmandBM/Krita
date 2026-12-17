"""Política compartilhada de caminhos: apenas código C/C++ e UI do Krita."""
import pathlib
import subprocess

SCOPES = ("all", "libs", "libs/image", "libs/ui", "libs/brush", "libs/pigment",
          "libs/resources", "libs/flake", "plugins", "krita")
ROOTS = {"libs", "plugins", "krita"}
EXTENSIONS = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp", ".ui"}
FORBIDDEN_PARTS = {"3rdparty", "thirdparty", "third-party", "external", "vendor", "vendored"}


def allowed_path(path, scope):
    if scope not in SCOPES:
        raise ValueError(f"Escopo inválido: {scope}")
    p = pathlib.PurePosixPath(path)
    if p.is_absolute() or not p.parts or p.parts[0] not in ROOTS:
        return False
    if any(x in {".", ".."} or x.startswith(".") or x.lower() in FORBIDDEN_PARTS for x in p.parts):
        return False
    if p.suffix.lower() not in EXTENSIONS:
        return False
    return scope == "all" or path.startswith(scope + "/")


def staged_paths(work, scope):
    # --no-renames verifica origem e destino; raw inclui modos e status.
    raw = subprocess.check_output(
        ["git", "diff", "--cached", "--raw", "--no-renames", "-z"], cwd=work
    ).split(b"\0")
    if raw[-1] != b"":
        raise ValueError("Diff inválido")
    items = raw[:-1]
    if len(items) % 2:
        raise ValueError("Diff inválido")
    paths = []
    for meta, name in zip(items[::2], items[1::2]):
        old, new, _, _, status = meta.decode("ascii").split()
        path = name.decode("utf-8")
        if old.lstrip(":") not in {"000000", "100644"} or new not in {"000000", "100644"}:
            raise ValueError(f"Modo de arquivo proibido: {path}")
        if status not in {"A", "M", "D"} or not allowed_path(path, scope):
            raise ValueError(f"Arquivo proibido: {path}")
        paths.append(path)
    return paths
