"""Select build targets and CTest cases from the configured CMake project."""
import json
import pathlib
import re
import subprocess
import sys

TEST_DIRS = {"test", "tests", "autotest", "autotests"}
IGNORE_PREFIX = TEST_DIRS | {"src"}
BUILD_TYPES = {"EXECUTABLE", "STATIC_LIBRARY", "SHARED_LIBRARY", "MODULE_LIBRARY", "OBJECT_LIBRARY"}
HEADERS = {".h", ".hh", ".hpp", ".hxx", ".inl", ".ipp"}
IMPLEMENTATIONS = {".c", ".cc", ".cpp", ".cxx"}


def normalized(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def relative(path, root):
    p = pathlib.Path(path)
    try:
        return (p if p.is_absolute() else root / p).resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_targets(source, build):
    reply = build / ".cmake/api/v1/reply"
    indices = sorted(reply.glob("index-*.json"))
    if not indices:
        raise ValueError("CMake File API did not produce an index")
    model = read_json(reply / read_json(indices[-1])["reply"]["codemodel-v2"]["jsonFile"])
    configs = model["configurations"]
    if len(configs) != 1:
        raise ValueError("Expected a single CMake configuration (Ninja)")
    targets = {}
    for item in configs[0]["targets"]:
        data = read_json(reply / item["jsonFile"])
        if data["type"] not in BUILD_TYPES:
            continue
        directory = relative(data["paths"]["source"], source)
        if directory is None:
            continue
        sources = {relative(x["path"], source) for x in data.get("sources", [])
                   if not x.get("isGenerated")}
        targets[item["id"]] = {
            "name": data["name"], "type": data["type"], "dir": directory,
            "sources": sorted(s for s in sources if s is not None),
            "deps": {x["id"] for x in data.get("dependencies", [])},
            "artifacts": [str((build / x["path"]).resolve()) for x in data.get("artifacts", [])],
        }
    return targets


def tests_json(build):
    data = subprocess.check_output(["ctest", "--test-dir", str(build),
                                    "--show-only=json-v1"], text=True)
    return json.loads(data)["tests"]


def registered_targets(targets, tests):
    names = {x["name"] for x in tests
             if not any(p.get("name") == "DISABLED" and p.get("value")
                        for p in x.get("properties", []))}
    result = {}
    for uid, target in targets.items():
        if target["type"] != "EXECUTABLE":
            continue
        parts = pathlib.PurePosixPath(target["dir"]).parts
        prefix = "-".join(p for p in parts if p not in IGNORE_PREFIX)
        expected = (prefix + "-" if prefix else "") + target["name"]
        matches = {n for n in (expected, target["name"]) if n in names}
        if len(matches) == 1:
            result[uid] = matches.pop()
    return result


def dependencies(uid, targets):
    pending = [uid]
    seen = set()
    while pending:
        item = pending.pop()
        if item in seen:
            continue
        seen.add(item)
        pending.extend(targets.get(item, {}).get("deps", set()) - seen)
    return seen


def includes_changed(source, test_sources, changed):
    filename = pathlib.PurePosixPath(changed).name
    stem = pathlib.PurePosixPath(changed).stem
    for entry in test_sources:
        path = source / entry
        if path.suffix.lower() not in IMPLEMENTATIONS | HEADERS or not path.is_file():
            continue
        data = path.read_text(encoding="utf-8", errors="replace")
        for include in re.findall(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]', data, re.M):
            part = pathlib.PurePosixPath(include)
            if part.name == filename or (part.stem == stem and part.suffix.lower() in HEADERS):
                return True
    return False


def select(source, targets, tests, changed, scope):
    registered = registered_targets(targets, tests)
    selected = set()
    build_ids = set()
    evidence = {}
    if not changed:
        # Baseline-only is deliberately restricted to an explicitly chosen library.
        if not re.fullmatch(r"libs/[^/]+", scope):
            raise ValueError("baseline_only requires a specific libs/<module> scope")
        selected = {u for u in registered if targets[u]["dir"].startswith(scope + "/")}
        evidence["scope"] = scope
    else:
        for path in changed:
            p = pathlib.PurePosixPath(path)
            owners = {u for u,t in targets.items() if path in t["sources"]}
            # Headers may be omitted from CMake's explicit source lists.
            if p.suffix.lower() in HEADERS:
                owners |= {u for u,t in targets.items()
                           if any(pathlib.PurePosixPath(s).parent == p.parent
                                  and pathlib.PurePosixPath(s).stem == p.stem
                                  and pathlib.PurePosixPath(s).suffix.lower() in IMPLEMENTATIONS
                                  for s in t["sources"])}
            # Do not build unrelated/disabled test executables that list a shared file.
            owners = {u for u in owners if u in registered or not (
                targets[u]["type"] == "EXECUTABLE"
                and set(pathlib.PurePosixPath(targets[u]["dir"]).parts) & TEST_DIRS
            )}
            # A test-only edit must map directly to a registered executable.
            is_test = bool(set(p.parts) & TEST_DIRS)
            direct = owners & registered.keys()
            if is_test:
                related = direct
                owners = direct
            else:
                production = owners - registered.keys()
                related = set(direct)
                for u in registered:
                    t = targets[u]
                    if not production.intersection(dependencies(u, targets)):
                        continue
                    name = normalized(p.stem)
                    named = bool(name) and normalized(t["name"]) in {
                        name, name+"test", "test"+name, name+"benchmark"
                    }
                    if named or includes_changed(source, t["sources"], path):
                        related.add(u)
            if not owners or not related:
                raise ValueError(f"No reliable target/test mapping for {path}; proposal blocked")
            build_ids |= owners
            selected |= related
            evidence[path] = {"targets": sorted(targets[u]["name"] for u in owners),
                              "tests": sorted(registered[u] for u in related)}
    if not selected:
        raise ValueError("No related registered tests; proposal blocked")
    # Prevent CTest fixture/dependency expansion into unrelated cases.
    chosen = {registered[u] for u in selected}
    for test in tests:
        if test["name"] not in chosen:
            continue
        for prop in test.get("properties", []):
            if prop["name"] in {"FIXTURES_REQUIRED", "FIXTURES_SETUP", "FIXTURES_CLEANUP", "DEPENDS"} and prop.get("value"):
                raise ValueError(f"Test {test['name']} uses fixtures/dependencies; needs manual mapping")
    build_ids |= selected
    return {"targets": sorted({targets[u]["name"] for u in build_ids}),
            "tests": sorted(chosen), "evidence": evidence,
            "test_artifacts": {registered[u]: targets[u]["artifacts"] for u in sorted(selected)}}


def main():
    action, src, bld, plan_path, changed_path, scope = sys.argv[1:7]
    source, build, plan_path = pathlib.Path(src).resolve(), pathlib.Path(bld).resolve(), pathlib.Path(plan_path)
    if action == "plan":
        plan = select(source, load_targets(source, build), tests_json(build),
                      read_json(pathlib.Path(changed_path)), scope)
        plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
        print("[TARGETED] " + json.dumps(plan, ensure_ascii=False), flush=True)
    elif action == "execute":
        plan = read_json(plan_path)
        if len(sys.argv) > 7 and sys.argv[7]:
            baseline = read_json(pathlib.Path(sys.argv[7]))
            if any(plan[k] != baseline[k] for k in ("targets", "tests", "test_artifacts")):
                raise ValueError("Patch plan differs from baseline; refusing to run different tests")
        jobs = __import__("os").environ.get("KRITA_BUILD_JOBS", "2")
        subprocess.run(["cmake", "--build", str(build), "--parallel", jobs,
                        "--target", *plan["targets"]], check=True)
        # Re-query after build: verify registered tests really point to selected executables.
        discovered = {t["name"]: t for t in tests_json(build)}
        for name, artifacts in plan["test_artifacts"].items():
            command = discovered.get(name, {}).get("command", [])
            if not command or str(pathlib.Path(command[0]).resolve()) not in artifacts:
                raise ValueError(f"CTest executable mismatch for {name}")
        pattern = "^(" + "|".join(re.escape(n) for n in plan["tests"]) + ")$"
        subprocess.run(["dbus-run-session", "--", "xvfb-run", "-a", "ctest",
                        "--test-dir", str(build), "-R", pattern, "--no-tests=error",
                        "--output-on-failure", "--timeout", "240", "--parallel", jobs,
                        "--output-junit", str(build / "ctest-results.xml")], check=True)
    else:
        raise ValueError(action)


if __name__ == "__main__":
    main()
