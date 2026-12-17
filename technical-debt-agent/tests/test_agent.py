"""Testes locais: git real, IA/build simulados (sem chamada externa)."""
import importlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

AGENT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT))
import scope
import agent
import validate
import targeted


def git(cwd, *args):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


class Tests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root = pathlib.Path(self.t.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "test@example.invalid")
        git(self.repo, "config", "user.name", "test")
        self.file = self.repo / "libs/image/test.cpp"
        self.file.parent.mkdir(parents=True)
        self.file.write_text("int main() { return 0; }\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")
        self.commit = git(self.repo, "rev-parse", "HEAD")

    def test_paths(self):
        self.assertTrue(scope.allowed_path("libs/image/a.cpp", "libs/image"))
        for name in ("libs/ui/a.cpp", ".github/a.cpp", "libs/image/CMakeLists.txt",
                     "libs/image/vendor/a.cpp", "libs/image/a.py", "libs/image/../ui/a.cpp"):
            self.assertFalse(scope.allowed_path(name, "libs/image"), name)
        self.file.write_text("int main() { return 1; }\n")
        git(self.repo, "add", ".")
        self.assertEqual(scope.staged_paths(self.repo, "libs/image"), ["libs/image/test.cpp"])

    def test_symlink(self):
        p = self.file.with_name("link.cpp")
        p.symlink_to(self.file)
        git(self.repo, "add", ".")
        with self.assertRaises(ValueError):
            scope.staged_paths(self.repo, "libs/image")

    def test_open_model_only(self):
        debt = {"category":"segurança","title":"Uso de ponteiro"}
        key = agent.debt_key(debt)
        def pr(model, state):
            return {"title": f"[TD-{key}] [{model}] Uso de ponteiro", "state":state}
        prs = [pr("a","OPEN"), pr("a","CLOSED"), pr("b","OPEN"), pr("a","MERGED")]
        self.assertEqual(len(agent.open_model_prs(prs,"a")), 1)
        self.assertEqual(agent.normalized_title("Uso: PÓnteiro"), agent.normalized_title("uso ponteiro"))

    def test_replenishment(self):
        def debt(title, confidence):
            return {"category":"segurança", "title":title, "confidence":confidence,
                    "minutes":30, "evidence":"libs/image/test.cpp"}
        a, b, c = debt("A","media"), debt("B","alta"), debt("C","alta")
        context = self.root/"context.json"
        context.write_text(json.dumps({"issues":[], "pull_requests":[]}))
        batches = [[a,b],[c]]
        def fake_codex(prompt, output, cwd, schema):
            output.write_text(json.dumps({"debts":batches.pop(0)}))
            return {"turn_completed":True, "sandbox_error":False, "source_read_commands":1, "source_paths":["libs/image/test.cpp"]}
        def fake_patch(d, key, tmp, out, selected):
            self.assertEqual(selected,"libs/image")
            return None
        with patch.dict(os.environ, AI_MODEL="test/model", DEBT_SCOPE="libs/image",
                        DEBT_CONTEXT=str(context), RUNNER_TEMP=str(self.root),
                        PUBLISH="true", MAX_FINDINGS="2", MAX_DISCOVERY_ROUNDS="3"), \
             patch.object(agent,"codex",side_effect=fake_codex), \
             patch.object(agent,"generate_patch",side_effect=fake_patch), \
             patch.object(agent,"run",return_value=self.commit+"\n"), \
             patch.object(agent,"AGENT",AGENT):
            agent.main()
        report=json.loads((self.root/"debt-output/discovery-report.json").read_text())
        self.assertEqual(report["generated_patches"],2)
        self.assertEqual(len(batches),0)

    def test_discovery_audit(self):
        def events(command, output, exit_code=0):
            return "\n".join(json.dumps(x) for x in [
                {"type":"item.completed", "item":{"type":"command_execution",
                  "command":command,"aggregated_output":output,"exit_code":exit_code}},
                {"type":"turn.completed"}])
        good = agent.audit_events(events("sed -n '1,20p' libs/image/test.cpp", "int x = 0;"), "libs/image")
        agent.require_audit(good, discovery=True)
        self.assertEqual(good["source_paths"], ["libs/image/test.cpp"])
        for command, output, code in [
            ("ls libs/image", "test.cpp", 0),
            ("rg --files libs/image", "libs/image/test.cpp", 0),
            ("cat libs/ui/test.cpp", "int x;", 0),
            ("cat libs/image/test.cpp", "bwrap: loopback: Operation not permitted", 1),
        ]:
            audit = agent.audit_events(events(command, output, code), "libs/image")
            with self.assertRaises(RuntimeError):
                agent.require_audit(audit, discovery=True)

    def test_empty_round_retries_and_no_read_fails(self):
        context = self.root/"context.json"
        context.write_text(json.dumps({"issues":[], "pull_requests":[]}))
        valid = {"turn_completed":True, "sandbox_error":False, "source_read_commands":1,
                 "source_paths":["libs/image/test.cpp"]}
        results = [valid, valid, valid]
        def fake_codex(prompt, output, cwd, schema):
            output.write_text(json.dumps({"debts":[]}))
            return results.pop(0)
        with patch.dict(os.environ, AI_MODEL="test/model", DEBT_SCOPE="libs/image",
                        DEBT_CONTEXT=str(context), RUNNER_TEMP=str(self.root),
                        PUBLISH="false", MAX_FINDINGS="2", MAX_DISCOVERY_ROUNDS="3"), \
             patch.object(agent,"codex",side_effect=fake_codex), \
             patch.object(agent,"run",return_value=self.commit+"\n"), \
             patch.object(agent,"AGENT",AGENT):
            agent.main()
            report=json.loads((self.root/"debt-output/discovery-report.json").read_text())
            self.assertEqual(len(report["discovery_rounds"]),3)
            self.assertEqual(report["analysis_status"],"completed_no_findings_in_sample")
            results.append(dict(valid, source_read_commands=0))
            with self.assertRaises(RuntimeError):
                agent.main()
            report=json.loads((self.root/"debt-output/discovery-report.json").read_text())
            self.assertEqual(report["analysis_status"],"failed")
            self.assertEqual(report["discovery_rounds"][0]["status"],"failed")

    def test_validation_pipeline(self):
        source = self.root / "proposals"
        source.mkdir()
        dst = self.root / "results"
        report = {"base_commit": self.commit, "model":"test/model", "scope":"libs/image"}
        (source / "discovery-report.json").write_text(json.dumps(report))
        for key, content in [("a"*12, "valid"), ("b"*12, "bad")]:
            self.file.write_text(f"// {content}\n")
            raw = subprocess.check_output(["git","diff","--binary"], cwd=self.repo)
            (source/f"{key}.patch").write_bytes(raw)
            (source/f"{key}.json").write_text("{}")
        git(self.repo,"restore",".")
        fake = self.root/"build-tools"
        fake.mkdir()
        (fake/"build-and-test.sh").write_text('set -eu\nmkdir -p "$2"\nif grep -q bad "$1/libs/image/test.cpp"; then exit 9; fi\necho \'{"targets":["kritaimage","test"],"tests":["libs-image-test"]}\' > "$6"\necho \'<testsuite><testcase name="libs-image-test"/></testsuite>\' > "$2/ctest-results.xml"\n')
        with patch.object(validate,"ROOT",self.repo), patch.object(validate,"AGENT",fake), \
             patch.object(sys,"argv",["validate.py",str(source),str(dst)]), \
             patch.dict(os.environ, DEBT_SCOPE="libs/image",AI_MODEL="test/model",BASELINE_ONLY="false",RUNNER_TEMP=str(self.root)), \
             patch("subprocess.check_output", wraps=subprocess.check_output) as wrapped:
            # validate.main reads HEAD from cwd. Other calls have explicit cwd.
            original = subprocess.check_output
            def routed(args, **kwargs):
                if args==["git","rev-parse","HEAD"]:
                    return self.commit+"\n"
                return wrapped._mock_wraps(args, **kwargs)
            wrapped.side_effect = routed
            # run() default cwd is bound at import, so change cwd for exact CLI behavior.
            old = pathlib.Path.cwd()
            try:
                os.chdir(self.repo)
                # Reload to bind ROOT correctly, then use mock build script.
                module = importlib.reload(validate)
                module.AGENT = fake
                module.main()
            finally:
                os.chdir(old)
        data=json.loads((dst/"validation-report.json").read_text())
        self.assertEqual(data["baseline"],"per_patch")
        self.assertTrue(data["validated"][0]["baseline_passed"])
        self.assertEqual(data["validated"][0]["tests"],["libs-image-test"])
        self.assertEqual([x["key"] for x in data["validated"]],["a"*12])
        self.assertEqual([x["key"] for x in data["rejected"]],["b"*12])
        self.assertTrue((dst/("a"*12+".patch")).exists())
        self.assertFalse((dst/("b"*12+".patch")).exists())

    def test_logging_and_timeout(self):
        log = self.root / "stream.log"
        validate.run_logged(["bash", "-c", "echo stdout; echo stderr >&2"],
                            log, self.repo, os.environ.copy(), 10)
        self.assertEqual(log.read_text(), "stdout\nstderr\n")
        with self.assertRaises(subprocess.CalledProcessError) as error:
            validate.run_logged(["bash", "-c", "echo failed; exit 7"],
                                log, self.repo, os.environ.copy(), 10)
        self.assertEqual(error.exception.returncode, 7)
        self.assertIn("failed", log.read_text())
        with self.assertRaises(subprocess.TimeoutExpired):
            validate.run_logged(["bash", "-c", "sleep 60"],
                                log, self.repo, os.environ.copy(), 0.2)

    def test_targeted_selection(self):
        def target(name, directory, files, deps=(), kind="EXECUTABLE"):
            return {"name":name,"dir":directory,"sources":files,
                    "deps":set(deps),"type":kind,"artifacts":["/tmp/"+name]}
        targets = {
            "lib":target("kritaimage","libs/image",["libs/image/test.cpp"],kind="SHARED_LIBRARY"),
            "direct":target("test_test","libs/image/tests",["libs/image/tests/test_test.cpp"],["lib"]),
            "other":target("other_test","libs/image/tests",["libs/image/tests/other_test.cpp"],["lib"]),
            "ui":target("test_test_ui","libs/ui/tests",["libs/ui/tests/test_test_ui.cpp"],["lib"]),
            "broken":target("test_broken","libs/image/tests",["libs/image/test.cpp"],["lib"]),
        }
        tests = [{"name":"libs-image-test_test"},{"name":"libs-image-other_test"},
                 {"name":"libs-ui-test_test_ui"}]
        result = targeted.select(self.repo, targets, tests, ["libs/image/test.cpp"], "all")
        self.assertEqual(result["targets"],["kritaimage","test_test"])
        self.assertEqual(result["tests"],["libs-image-test_test"])
        self.assertEqual(targeted.select(self.repo, targets, tests,
            ["libs/image/test.h"],"all")["tests"],["libs-image-test_test"])
        with self.assertRaises(ValueError):
            targeted.select(self.repo, targets, tests, ["libs/image/unmapped.cpp"], "all")
        with self.assertRaises(ValueError):
            targeted.select(self.repo, targets, tests, [], "all")
        self.assertEqual(targeted.select(self.repo, targets, tests, [], "libs/image")["tests"],
                         ["libs-image-other_test","libs-image-test_test"])

    def test_test_file_only(self):
        targets = {"t":{"name":"case","dir":"libs/image/tests","type":"EXECUTABLE",
                        "sources":["libs/image/tests/case.cpp"],"deps":set(),
                        "artifacts":["/tmp/case"]}}
        plan = targeted.select(self.repo, targets, [{"name":"libs-image-case"}],
                               ["libs/image/tests/case.cpp"], "all")
        self.assertEqual(plan["tests"],["libs-image-case"])
        self.assertEqual(plan["targets"],["case"])

    def test_flexible_selection_and_reviewed_mappings(self):
        def target(name, directory, sources, deps=(), kind="SHARED_LIBRARY"):
            return {"name":name, "dir":directory, "sources":sources,
                    "deps":set(deps), "type":kind, "artifacts":[]}
        brush="libs/brush/kis_text_brush_factory.cpp"
        hdr="plugins/impex/rgbe/RGBEImport.cpp"
        unrelated="libs/brush/unmapped.cpp"
        targets={
            "brush": target("kritalibbrush","libs/brush",[brush,unrelated]),
            "hdr": target("kritargbeimport","plugins/impex/rgbe",[hdr],kind="MODULE_LIBRARY"),
            "testbrush": target("KisBrushModelTest","libs/brush/tests",[],["brush"],"EXECUTABLE"),
            "testhdr": target("kis_rgbe_test","plugins/impex/rgbe/tests",[],[],"EXECUTABLE"),
            "other": target("other_test","libs/brush/tests",[],["brush"],"EXECUTABLE"),
        }
        tests=[{"name":"KisBrushModelTest"},{"name":"kis_rgbe_test"},{"name":"other_test"}]
        plan=targeted.select(self.repo,targets,tests,[brush,hdr],"all")
        self.assertEqual(plan["tests"],["KisBrushModelTest","kis_rgbe_test"])
        self.assertIn("kritargbeimport",plan["targets"])
        with self.assertRaises(ValueError):
            targeted.select(self.repo,targets,tests,[unrelated],"all")
        plan=targeted.select(self.repo,targets,tests,[unrelated],"all",allow_partial=True)
        self.assertEqual(plan["targets"],["kritalibbrush"])
        self.assertEqual(plan["tests"],[])
        self.assertEqual(plan["untested_paths"],[unrelated])
        plan=targeted.select(self.repo,targets,tests,[brush,unrelated],"all",allow_partial=True)
        self.assertEqual(plan["tests"],["KisBrushModelTest"])
        self.assertEqual(plan["untested_paths"],[unrelated])
        with self.assertRaises(ValueError):
            targeted.select(self.repo,targets,tests,["libs/image/no-owner.cpp"],"all",allow_partial=True)

    def test_flexible_validation_pipeline(self):
        source=self.root/"proposals"
        source.mkdir()
        (source/"discovery-report.json").write_text(json.dumps(
            {"base_commit":self.commit,"model":"test/model","scope":"libs/image"}))
        for key, value in [("a"*12,"good"),("b"*12,"bad")]:
            self.file.write_text("// "+value+"\n")
            (source/f"{key}.patch").write_bytes(subprocess.check_output(["git","diff","--binary"],cwd=self.repo))
            (source/f"{key}.json").write_text("{}")
        git(self.repo,"restore",".")
        fake=self.root/"fake"
        fake.mkdir()
        (fake/"build-and-test.sh").write_text(
            "set -eu\nif grep -q bad \"$1/libs/image/test.cpp\"; then exit 9; fi\n"
            "echo '{\"targets\":[\"kritaimage\"],\"tests\":[],\"untested_paths\":[\"libs/image/test.cpp\"]}' > \"$6\"\n")
        old=pathlib.Path.cwd()
        try:
            os.chdir(self.repo)
            importlib.reload(validate)
            validate.AGENT=fake
            dst=self.root/"flex"
            with patch.object(sys,"argv",["validate.py",str(source),str(dst)]), patch.dict(
                os.environ, AI_MODEL="test/model",DEBT_SCOPE="libs/image",BASELINE_ONLY="false",
                RUNNER_TEMP=str(self.root),VALIDATION_POLICY="flexible",VALIDATION_DEPS_OK="success"):
                validate.main()
            report=json.loads((dst/"validation-report.json").read_text())
            self.assertEqual([x["key"] for x in report["compile_only"]],["a"*12])
            self.assertEqual([x["key"] for x in report["rejected"]],["b"*12])
            self.assertFalse((dst/("b"*12+".patch")).exists())
            self.assertEqual(set(validate.publication_entries(report,"flexible")),{"a"*12})
            self.assertIn("SOMENTE COMPILAÇÃO",validate.validation_description(report["compile_only"][0]))

            dst=self.root/"pending"
            with patch.object(sys,"argv",["validate.py",str(source),str(dst)]), patch.dict(
                os.environ, AI_MODEL="test/model",DEBT_SCOPE="libs/image",BASELINE_ONLY="false",
                RUNNER_TEMP=str(self.root),VALIDATION_POLICY="flexible",VALIDATION_DEPS_OK="failure"):
                validate.main()
            report=json.loads((dst/"validation-report.json").read_text())
            self.assertEqual(len(report["pending"]),2)
            self.assertFalse(report["validated"])
            self.assertTrue((dst/("a"*12+".patch")).is_file())
            self.assertEqual(len(validate.publication_entries(report,"flexible")),2)
            self.assertIn("VALIDAÇÃO PENDENTE",validate.validation_description(report["pending"][0]))
            with self.assertRaises(ValueError):
                validate.publication_entries(dict(report,policy="strict"),"strict")
            with self.assertRaises(ValueError):
                validate.publication_entries(dict(report,rejected=[{"key":"a"*12}]),"flexible")
            report["pending"][0]["baseline_passed"]=True
            with self.assertRaises(ValueError):
                validate.publication_entries(report,"flexible")
        finally:
            os.chdir(old)

    def test_baseline_failure_blocks(self):
        fake = self.root/"fake"
        fake.mkdir()
        (fake/"build-and-test.sh").write_text("exit 1\n")
        dst=self.root/"failed"
        old=pathlib.Path.cwd()
        try:
            os.chdir(self.repo)
            importlib.reload(validate)
            validate.AGENT=fake
            with patch.object(sys,"argv",["validate.py",str(self.root/"unused"),str(dst)]), \
                 patch.dict(os.environ, DEBT_SCOPE="libs/image",AI_MODEL="test/model",BASELINE_ONLY="true",RUNNER_TEMP=str(self.root)):
                with self.assertRaises(SystemExit):
                    validate.main()
        finally:
            os.chdir(old)
        self.assertEqual(json.loads((dst/"validation-report.json").read_text())["baseline"],"failed")
        self.assertEqual(list(dst.glob("*.patch")),[])


if __name__ == "__main__":
    unittest.main()
