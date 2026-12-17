"""Validação direcionada fail-closed: baseline e patch com a mesma seleção de testes."""
import hashlib
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from scope import SCOPES, staged_paths

ROOT = pathlib.Path.cwd()
AGENT = pathlib.Path(__file__).resolve().parent


def run(args, cwd=ROOT, **kwargs):
    return subprocess.run(args, cwd=cwd, check=True, **kwargs)


def run_logged(args, log_path, cwd, env, timeout):
    """Stream both outputs to Actions and retain the same log in artifacts."""
    # pipefail preserves build/CTest failures even when tee succeeds.
    command = ["bash", "-o", "pipefail", "-c", '"$@" 2>&1 | tee "$0"',
               str(log_path), *args]
    with subprocess.Popen(command, cwd=cwd, env=env, start_new_session=True) as process:
        try:
            code = process.wait(timeout=timeout)
        except BaseException:
            # Stop Ninja, compiler, CTest and tee before deleting their worktree.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise
        if code:
            raise subprocess.CalledProcessError(code, args)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    src, dst = map(lambda x: pathlib.Path(x).resolve(), sys.argv[1:3])
    dst.mkdir(parents=True, exist_ok=True)
    scope = os.environ.get("DEBT_SCOPE", "all")
    model = os.environ["AI_MODEL"]
    if scope not in SCOPES:
        raise ValueError("Escopo inválido")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    baseline_only = os.environ.get("BASELINE_ONLY", "false").lower() == "true"
    if baseline_only and not re.fullmatch(r"libs/[^/]+", scope):
        raise SystemExit("baseline_only exige uma biblioteca específica (libs/<módulo>)")
    if not baseline_only:
        discovery = json.loads((src / "discovery-report.json").read_text())
        if (discovery["base_commit"], discovery["model"], discovery["scope"]) != (commit, model, scope):
            raise ValueError("Artefato não corresponde ao commit/modelo/escopo")
    report = {"base_commit": commit, "model": model, "scope": scope,
              "baseline": "pending" if baseline_only else "per_patch",
              "validation_mode": "targeted", "validated": [], "rejected": []}

    def save():
        (dst / "validation-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    save()
    with tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP")) as tmp:
        tmp = pathlib.Path(tmp)
        work = tmp / "source"
        build = tmp / "build"
        install = tmp / "install"
        # Sem tokens ou segredos no ambiente do código sob teste.
        env = {k: v for k, v in os.environ.items() if k in (
            "PATH", "LANG", "LC_ALL", "CC", "CXX", "CMAKE_PREFIX_PATH", "PKG_CONFIG_PATH",
            "KRITA_BUILD_JOBS", "CCACHE_DIR", "CCACHE_MAXSIZE", "CCACHE_BASEDIR")}
        env["HOME"] = str(tmp / "home")
        env["XDG_CONFIG_HOME"] = str(tmp / "home/config")
        env["XDG_CACHE_HOME"] = str(tmp / "home/cache")
        env["XDG_DATA_HOME"] = str(tmp / "home/data")
        env.setdefault("CCACHE_DIR", str(tmp / "ccache"))
        env.setdefault("CCACHE_MAXSIZE", "2G")
        env.setdefault("CCACHE_BASEDIR", str(tmp))

        def validate(label, paths, patch=None, expected=None):
            changed = tmp / "changed.json"
            changed.write_text(json.dumps(paths), encoding="utf-8")
            plan_path = dst / f"{label}-plan.json"
            run(["git", "-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(work), commit])
            try:
                shutil.rmtree(tmp / "home", ignore_errors=True)
                (tmp / "home").mkdir()
                if patch:
                    run(["git", "apply", "--check", "--index", str(patch)], cwd=work)
                    run(["git", "apply", "--index", str(patch)], cwd=work)
                    if sorted(staged_paths(work, scope)) != sorted(paths):
                        raise ValueError("Patch alterou a lista de arquivos")
                run_logged(["bash", str(AGENT / "build-and-test.sh"), str(work), str(build),
                            str(install), str(changed), scope, str(plan_path), str(expected or "")],
                           dst / f"{label}.log", cwd=work, env=env, timeout=9000)
                plan = json.loads(plan_path.read_text())
                result = ET.parse(build / "ctest-results.xml").getroot()
                cases = list(result.iter("testcase"))
                executed = {case.get("name") for case in cases if case.find("skipped") is None}
                if not plan["tests"] or executed != set(plan["tests"]) or any(
                    case.find("failure") is not None or case.find("error") is not None
                    or case.find("skipped") is not None for case in cases
                ):
                    raise ValueError("CTest não executou com sucesso exatamente os testes selecionados")
                return plan
            finally:
                if (build / "ctest-results.xml").is_file():
                    shutil.copy2(build / "ctest-results.xml", dst / f"{label}-ctest.xml")
                if (build / "CMakeFiles/CMakeConfigureLog.yaml").is_file():
                    shutil.copy2(build / "CMakeFiles/CMakeConfigureLog.yaml", dst / f"{label}-cmake.yaml")
                try:
                    run(["git", "worktree", "remove", "--force", str(work)])
                finally:
                    shutil.rmtree(build, ignore_errors=True)
                    shutil.rmtree(install, ignore_errors=True)

        errors = (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError,
                  ET.ParseError, OSError, KeyError)

        if baseline_only:
            try:
                validate("baseline", [])
            except errors as exc:
                report["baseline"] = "failed"
                report["baseline_error"] = str(exc)
                save()
                raise SystemExit("Baseline direcionada falhou") from exc
            report["baseline"] = "passed"
            save()
            return

        # Inspect each patch against the clean commit before selecting tests.
        def patch_paths(patch):
            run(["git", "-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(work), commit])
            try:
                run(["git", "apply", "--check", "--index", str(patch)], cwd=work)
                run(["git", "apply", "--index", str(patch)], cwd=work)
                paths = staged_paths(work, scope)
                if not paths:
                    raise ValueError("Patch vazio")
                return paths
            finally:
                run(["git", "worktree", "remove", "--force", str(work)])

        for patch in sorted(src.glob("*.patch")):
            key = patch.stem
            if not re.fullmatch(r"[0-9a-f]{12}", key):
                continue
            metadata = patch.with_suffix(".json")
            phase = "inspection"
            try:
                if patch.stat().st_size > 100000 or not metadata.is_file():
                    raise ValueError("Arquivo acima do limite ou metadados ausentes")
                paths = patch_paths(patch)
                phase = "baseline"
                original = validate(f"{key}-baseline", paths)
                phase = "patch"
                modified = validate(key, paths, patch, dst / f"{key}-baseline-plan.json")
                if original["tests"] != modified["tests"] or original["targets"] != modified["targets"]:
                    raise ValueError("O patch mudou a seleção de alvos/testes; revisão manual necessária")
                shutil.copy2(patch, dst / patch.name)
                shutil.copy2(metadata, dst / metadata.name)
                report["validated"].append({"key": key, "patch_sha256": digest(patch),
                                             "metadata_sha256": digest(metadata),
                                             "baseline_passed": True,
                                             "targets": modified["targets"],
                                             "tests": modified["tests"],
                                             "paths": paths})
                print(f"[VALIDATE] Aprovado: {key}", flush=True)
            except errors as exc:
                report["rejected"].append({"key": key, "phase": phase, "reason": str(exc)})
                print(f"[VALIDATE] Rejeitado: {key} ({phase}): {exc}", flush=True)
            finally:
                save()
    print(f"[SUMMARY] Aprovados: {len(report['validated'])}; rejeitados: {len(report['rejected'])}", flush=True)


if __name__ == "__main__":
    main()
