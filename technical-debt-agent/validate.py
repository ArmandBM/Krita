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
import time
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


def publication_entries(report, policy):
    """Reconfere as condições de cada categoria antes de usar credenciais de escrita."""
    if policy not in {"strict", "flexible"} or report.get("policy") != policy:
        raise ValueError("Política de publicação incompatível")
    result = {}
    rejected = {item["key"] for item in report["rejected"]}
    for category in ("validated", "compile_only", "partial_tests", "pending"):
        for item in report[category]:
            key = item["key"]
            if (not re.fullmatch(r"[0-9a-f]{12}", key) or key in result or key in rejected
                    or item["status"] != category or not item["paths"]
                    or not set(item["untested_paths"]).issubset(item["paths"])):
                raise ValueError("Entrada de publicação inconsistente")
            if category != "validated" and policy != "flexible":
                raise ValueError("Publicação parcial ou pendente não autorizada")
            if category == "pending":
                if (item["baseline_passed"] is not False or item["phase"] != "baseline"
                        or item["targets"] or item["tests"] or not item["reason"]
                        or set(item["untested_paths"]) != set(item["paths"])):
                    raise ValueError("Proposta pendente inconsistente")
            else:
                if item["baseline_passed"] is not True or not item["targets"]:
                    raise ValueError("Compilação não confirmada")
                if category == "validated" and (not item["tests"] or item["untested_paths"]):
                    raise ValueError("Testes completos não confirmados")
                if category == "compile_only" and (item["tests"] or
                        set(item["untested_paths"]) != set(item["paths"])):
                    raise ValueError("Relatório de compilação isolada inconsistente")
                if category == "partial_tests" and (not item["tests"] or not item["untested_paths"]):
                    raise ValueError("Relatório de testes parciais inconsistente")
            result[key] = item
    return result


def validation_description(item):
    messages = {
        "validated": "**VALIDAÇÃO DIRECIONADA APROVADA** — baseline e patch compilados e testes selecionados aprovados.",
        "compile_only": "**ATENÇÃO: SOMENTE COMPILAÇÃO** — baseline e patch compilados; nenhum teste relacionado executado.",
        "partial_tests": "**ATENÇÃO: VALIDAÇÃO PARCIAL** — baseline e patch compilados; testes selecionados aprovados, mas há arquivos sem teste associado.",
        "pending": "**ATENÇÃO: VALIDAÇÃO PENDENTE / NÃO VERIFICADA** — a baseline não pôde ser validada. Não há confirmação de compilação ou testes do patch; consulte o relatório e logs.",
    }
    return (messages[item["status"]] + "\n\nPR draft. Revisão humana obrigatória. "
            "Não representa cobertura integral, aprovação para merge ou validação em outras plataformas.")

def main():
    src, dst = map(lambda x: pathlib.Path(x).resolve(), sys.argv[1:3])
    dst.mkdir(parents=True, exist_ok=True)
    scope = os.environ.get("DEBT_SCOPE", "all")
    model = os.environ["AI_MODEL"]
    if scope not in SCOPES:
        raise ValueError("Escopo inválido")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    baseline_only = os.environ.get("BASELINE_ONLY", "false").lower() == "true"
    policy = os.environ.get("VALIDATION_POLICY", "strict")
    if policy not in {"strict", "flexible"}:
        raise ValueError("Política de validação inválida")
    flexible = policy == "flexible" and not baseline_only
    budget_minutes = int(os.environ.get("VALIDATION_BUDGET_MINUTES", "30"))
    if budget_minutes not in {15, 30, 60, 120}:
        raise ValueError("Orçamento de validação inválido")
    deadline = time.monotonic() + (150 if baseline_only else budget_minutes) * 60
    deps_ok = os.environ.get("VALIDATION_DEPS_OK", "success") == "success"
    if baseline_only and not deps_ok:
        raise ValueError("Dependências de compilação indisponíveis")
    if baseline_only and not re.fullmatch(r"libs/[^/]+", scope):
        raise SystemExit("baseline_only exige uma biblioteca específica (libs/<módulo>)")
    if not baseline_only:
        discovery = json.loads((src / "discovery-report.json").read_text())
        if (discovery["base_commit"], discovery["model"], discovery["scope"]) != (commit, model, scope):
            raise ValueError("Artefato não corresponde ao commit/modelo/escopo")
    report = {"base_commit": commit, "model": model, "scope": scope,
              "baseline": "pending" if baseline_only else "per_patch",
              "validation_mode": "targeted-flex-v1", "policy": policy,
              "budget_minutes": budget_minutes, "validated": [], "compile_only": [],
              "partial_tests": [], "pending": [], "rejected": []}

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
        env["VALIDATION_POLICY"] = "flexible" if flexible else "strict"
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
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired("orçamento total de validação", budget_minutes * 60)
                if not deps_ok:
                    raise OSError("Instalação de dependências não concluída")
                run_logged(["bash", str(AGENT / "build-and-test.sh"), str(work), str(build),
                            str(install), str(changed), scope, str(plan_path), str(expected or "")],
                           dst / f"{label}.log", cwd=work, env=env, timeout=min(9000, remaining))
                plan = json.loads(plan_path.read_text())
                if not plan["targets"]:
                    raise ValueError("Plano sem alvos")
                if not plan["tests"]:
                    if not flexible or not plan.get("untested_paths"):
                        raise ValueError("Plano sem testes fora da política flexível")
                    return plan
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

        def retain(patch, metadata, entry, category):
            shutil.copy2(patch, dst / patch.name)
            shutil.copy2(metadata, dst / metadata.name)
            report[category].append(entry)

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
                entry = {"key": key, "patch_sha256": digest(patch),
                         "metadata_sha256": digest(metadata), "paths": paths}
                # Nunca flexibilize a verificação de integridade/escopo.
                data = json.loads(metadata.read_text())
                if not isinstance(data, dict):
                    raise ValueError("Metadados inválidos")
                phase = "baseline"
                try:
                    original = validate(f"{key}-baseline", paths)
                except errors as exc:
                    if not flexible:
                        raise
                    reason = str(exc)[:2000]
                    log = dst / f"{key}-baseline.log"
                    if log.is_file():
                        # Inclui o erro real, não somente o código de saída do subprocesso.
                        reason += "\n" + log.read_text(errors="replace")[-2000:]
                    entry.update(status="pending", baseline_passed=False, phase=phase,
                                 reason=reason, targets=[], tests=[], untested_paths=paths)
                    retain(patch, metadata, entry, "pending")
                    print(f"[VALIDATE] Pendente: {key} (baseline): {exc}", flush=True)
                    continue
                phase = "patch"
                # Após baseline aprovada, falha no patch é bloqueante. Nem mesmo
                # timeout do patch é rebaixado a pendente, pois pode ser regressão.
                modified = validate(key, paths, patch, dst / f"{key}-baseline-plan.json")
                if any(original.get(k, []) != modified.get(k, []) for k in
                       ("tests", "targets", "untested_paths", "test_artifacts")):
                    raise ValueError("O patch mudou a seleção de alvos/testes; revisão manual necessária")
                untested = modified.get("untested_paths", [])
                category = ("compile_only" if not modified["tests"] else
                            "partial_tests" if untested else "validated")
                if category != "validated" and not flexible:
                    raise ValueError("Validação incompleta na política estrita")
                entry.update(status=category, baseline_passed=True, targets=modified["targets"],
                             tests=modified["tests"], untested_paths=untested)
                retain(patch, metadata, entry, category)
                print(f"[VALIDATE] {category}: {key}", flush=True)
            except errors as exc:
                report["rejected"].append({"key": key, "phase": phase, "reason": str(exc)})
                print(f"[VALIDATE] Rejeitado: {key} ({phase}): {exc}", flush=True)
            finally:
                save()
    print(f"[SUMMARY] Testados: {len(report['validated'])}; somente compilados: {len(report['compile_only'])}; "
          f"testes parciais: {len(report['partial_tests'])}; pendentes: {len(report['pending'])}; "
          f"rejeitados: {len(report['rejected'])}", flush=True)


if __name__ == "__main__":
    main()
