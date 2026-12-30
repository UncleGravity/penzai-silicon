"""Exercise the public commands from a directory outside the source tree."""
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import onnx

from shohin import Model, evaluate
from shohin.device import backends

ROOT = Path(__file__).resolve().parents[2]


def command(*args, ok=True, env=None):
    proc = subprocess.run([*args, "--json"], capture_output=True, text=True, env=env, timeout=120)
    if ok:
        if proc.returncode:
            raise AssertionError(proc.stderr)
        return json.loads(proc.stdout)
    if proc.returncode == 0 or "Traceback" in proc.stderr:
        raise AssertionError(proc.stdout + proc.stderr)
    return proc.stderr


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        cls.model = cls.folder / "tone model"
        cls.cli = ROOT / "cli/shohin"
        subprocess.run([sys.executable, ROOT/"examples/tone.py", cls.model], check=True)
        cls.wav = cls.model / "high.wav"
        cls.accord = ROOT / "cli/accord"
        cls.native = backends()
        # Keep the legacy package path covered: no explicit input metadata.
        manifest = cls.model / "package.json"
        meta = json.loads(manifest.read_text())
        meta.pop("inputs")
        manifest.write_text(json.dumps(meta))

    def test_mapping_and_rejection(self):
        unknown = Model.load(self.model, backend="ref").inspect(layers=True)
        self.assertNotIn("estimated_tiles", unknown)
        self.assertNotIn("m", unknown["layers"][0])
        plan = command(self.cli, "inspect", self.model, "--layers", "--input", self.wav)
        self.assertEqual(plan["frames"], 1)
        global_json = subprocess.check_output([self.cli, "--json", "run", self.model, self.wav], cwd=self.folder)
        self.assertEqual(json.loads(global_json)["action"], "high")
        self.assertEqual(len(plan["layers"]), 2)
        result = command(self.cli, "run", self.model, self.wav, "--backend", "ref",
                         "--profile", "--repeat", "2", "--warmup", "1")
        self.assertEqual(result["tiles"], plan["estimated_tiles"])
        self.assertEqual(result["sent"] + result["received"], plan["estimated_wire_bytes"])
        self.assertNotIn("rtl_cycles", result)
        report = self.folder/"results.json"
        results = command(self.cli, "eval", self.model, "--dataset", self.model/"clips.csv", "--output", report)
        self.assertEqual(results, json.loads(report.read_text()))
        self.assertEqual(results["summary"][0]["correct"], 2)
        self.assertEqual(results["summary"][0]["false_triggers"], 0)
        command(self.cli, "run", self.model, self.wav, "--repeat", "0", ok=False)

    def test_custom_export(self):
        # A user can keep packages and the evaluation CSV in different directories.
        custom = shutil.copytree(self.model, self.folder / "my export")
        dataset = self.model / "clips.csv"
        report = evaluate([self.model, custom], dataset)
        self.assertEqual(report["dataset_sha256"], hashlib.sha256(dataset.read_bytes()).hexdigest())
        self.assertEqual(report["clips"][1]["sha256"], hashlib.sha256(self.wav.read_bytes()).hexdigest())
        self.assertEqual([m["correct"] for m in report["summary"]], [2, 2])
        manifest = custom / "package.json"
        meta = json.loads(manifest.read_text())
        frontend = custom / "frontend.onnx"
        graph = onnx.load(frontend)
        for node in graph.graph.node:
            if node.output[0] == "mel/features":
                node.output[0] = "mel"
        graph.graph.output[0].name = "mel"
        onnx.save(graph, frontend)
        meta["artifacts"][frontend.name] = hashlib.sha256(frontend.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "mel/features"):
            Model.load(custom)

    def test_invalid_labels_and_clip_ids(self):
        invalid = self.folder / "invalid"
        invalid.mkdir()
        manifest = json.loads((self.model / "package.json").read_text())
        for labels in ("low", ["low", " "], ["low", None]):
            (invalid / "package.json").write_text(json.dumps(dict(manifest, intents=labels)))
            self.assertIn("intent labels", command(self.cli, "inspect", invalid, ok=False))
        clips = self.folder / "blank-id.csv"
        clips.write_text("id,wav,label\n ,high.wav,high\n")
        self.assertIn("unique ids", command(self.cli, "eval", self.model, "--dataset", clips, ok=False))

    def test_captures(self):
        plans = ["onnx", "ref"]
        if "rtl" in command(self.cli, "info")["backend_support"]:
            plans.append("rtl")
        baseline = {}
        for backend in plans:
            path = self.folder/backend
            result = command(self.cli, "run", self.model, self.wav, "--backend", backend, "--capture", path)
            self.assertEqual(result["action"], "high")
            self.assertNotIn("median_ms", result)
            record = json.loads((path/"manifest.json").read_text())
            for call in record["projections"]:
                self.assertFalse(any(field.endswith("_ms") for field in call))
            with np.load(path/"tensors.npz") as record:
                for name, value in baseline.items():
                    np.testing.assert_array_equal(value, record[name], strict=True)
                baseline = dict(record)
            self.assertIn("already exists", command(self.cli, "run", self.model, self.wav, "--capture", path, ok=False))
        check = self.accord
        for backend in plans:
            self.assertEqual(command(check, "check", self.folder/backend)["status"], "passed")
        command(check, "diff", self.folder/"ref", path)
        baseline["tx0"][24] ^= 1
        np.savez(path/"tensors.npz", **baseline)
        command(check, "check", path, ok=False)
        command(check, "diff", self.folder/"onnx", path)  # common outputs still agree

    def test_model_api(self):
        model = Model.load(str(self.model))
        self.assertEqual(model.inputs, ("wav",))
        self.assertEqual(model.run(self.wav).action, "high")
        self.assertEqual(model.run(self.model / "low.wav").action, "low")
        self.assertIsNone(model.run(self.model / "unrelated.wav").action)
        self.assertEqual(model.run(self.wav).wire_bytes, 0)
        with self.assertRaisesRegex(ValueError, "requires a WAV"):
            model.run()
        self.assertIn("requires a WAV", command(self.cli, "run", self.model, ok=False))
        with self.assertRaisesRegex(ValueError, "Unsupported backend"):
            Model.load(self.model, backend="fpga")
        for backend in self.native:
            if backend == "chip":
                continue
            result = Model.load(self.model, backend=backend).run(self.wav, profile=True)
            endpoint = result.profile["endpoint"]
            self.assertEqual(endpoint["scope"], "projection")
            self.assertEqual(endpoint["scheduling"], "wait_first")
            self.assertEqual(len(endpoint["worker_sha256"]), 64)
            self.assertEqual(result.action, "high")
            self.assertEqual(result.wire_bytes, result.sent + result.received)
            self.assertGreater(result.wire_bytes, 0)
            if backend == "rtl":
                self.assertGreater(result.cycles, 0)
            else:
                self.assertIsNone(result.cycles)

    def test_no_external_input(self):
        # Project two rows, then keep only the first for the readout.
        fixed = self.folder / "fixed"
        fixed.mkdir()
        meta = json.loads((self.model / "package.json").read_text())
        meta.update(inputs=[], artifacts={})
        for name in ("full.onnx", "host.onnx"):
            graph = onnx.load(self.model / name)
            del graph.graph.input[:2]
            graph.graph.initializer.append(onnx.numpy_helper.from_array(np.array([[[0.1, 0.9], [0.9, 0.1]]], "f4"), "mel"))
            for port in [*graph.graph.input, *graph.graph.output]:
                if port.name in ("raw0", "a8_0"):
                    port.type.tensor_type.shape.dim[1].dim_value = 2
                elif port.name in ("raw1", "a8_1"):
                    port.type.tensor_type.shape.dim[1].dim_param = "readout_rows"
            for i, node in enumerate(graph.graph.node):
                if node.op_type == "Relu":
                    graph.graph.initializer.append(onnx.numpy_helper.from_array(np.array([0], "i8"), "row"))
                    take = onnx.helper.make_node("Gather", ["rows", "row"], [node.output[0]], axis=1)
                    node.output[0] = "rows"
                    graph.graph.node.insert(i + 1, take)
                    break
            onnx.checker.check_model(graph)
            onnx.save(graph, fixed / name)
        weights = "native-ffns.npz"
        (fixed / weights).write_bytes((self.model / weights).read_bytes())
        for file in fixed.iterdir():
            meta["artifacts"][file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
        manifest = fixed / "package.json"
        manifest.write_text(json.dumps(meta))
        self.assertEqual(Model.load(fixed).run().action, "high")
        details = command(self.cli, "inspect", fixed, "--layers")
        self.assertEqual(details["inputs"], [])
        self.assertEqual(details["frames"], 2)
        self.assertEqual([p["m"] for p in details["layers"]], [2, 1])
        self.assertEqual(details["products"], 2 * 16 * 2 + 16 * 16)
        self.assertEqual(details["padded_products"], 2 * 16 * 62 + 16 * 48)
        with self.assertRaisesRegex(ValueError, "WAV model"):
            evaluate([fixed], self.model / "clips.csv")
        self.assertIn("takes no input", command(self.cli, "run", fixed, self.wav, ok=False))
        for backend in ("onnx", "ref", "rtl"):
            if backend == "rtl" and backend not in self.native:
                continue
            record = self.folder / f"fixed-{backend}"
            run = command(self.cli, "run", fixed, "--backend", backend, "--capture", record)
            self.assertEqual(run["action"], "high")
            self.assertEqual(run["projections"], 0 if backend == "onnx" else 2)
            if backend == "ref":
                self.assertEqual(run["tiles"], details["estimated_tiles"])
                self.assertEqual(run["wire_bytes"], details["estimated_wire_bytes"])
            self.assertIsNone(json.loads((record / "manifest.json").read_text())["input"])
            self.assertEqual(command(self.accord, "check", record)["status"], "passed")
        command(self.accord, "diff", self.folder / "fixed-onnx", record)
        command(self.accord, "check", record, "--input", self.wav, ok=False)
        manifest.write_text(json.dumps(dict(meta, inputs=["unknown"])))
        with self.assertRaisesRegex(ValueError, "package inputs"):
            Model.load(fixed)

    def test_conflicting_targets(self):
        for args in (["run", self.model, self.wav], ["bench", "matmul"], ["diagnose"],
                     ["eval", self.model, "--dataset", self.model / "clips.csv"]):
            error = command(self.cli, *args, "--backend=ref", "--backend", "rtl", ok=False)
            self.assertIn("--backend only once", error)
        error = command(self.cli, "info", "--board=a", "--board=-b", ok=False)
        self.assertIn("--board only once", error)

    def test_diagnostic(self):
        test = command(self.cli, "diagnose", "--repeat", "2", "--march")
        self.assertTrue(test["pass"])
        self.assertEqual(test["backend"], "ref")
        self.assertEqual(test["iteration"], 2)
        self.assertTrue(test["march"])
        if "rtl" in self.native:
            test = command(self.cli, "diagnose", "--backend", "rtl", "--paired")
            self.assertTrue(test["pass"])
            self.assertLess(test["paired_sram_ops"], test["serial_sram_ops"])
        for args in (["--repeat", "0"], ["--dwell-ms", "-1"], ["--backend", "onnx"]):
            command(self.cli, "diagnose", *args, ok=False)

    def test_missing_native_build(self):
        env = dict(os.environ, SHOHIN_BIN=str(self.folder / "missing"))
        info = command(self.cli, "info", env=env)
        self.assertEqual(info["backend_support"], ["onnx"])
        self.assertFalse(info["board_probed"])
        self.assertEqual(info["shohin"], version("shohin"))
        # The KR260 can run native commands without installing Python packages.
        env["PYTHONPATH"] = str(ROOT / "runtime/python")
        bare = command(sys.executable, "-S", "-m", "shohin", "info", env=env)
        self.assertEqual(bare, info)
        error = command(self.cli, "run", self.model, self.wav, "--backend", "rtl", ok=False, env=env)
        self.assertIn("SHOHIN_BIN", error)

    def test_remote_args(self):
        # No network. Test POSIX-shell quoting, remote file names and recursion guard.
        fake = self.folder / "ssh"
        fake.write_text('#!/bin/sh\nfor last do :; done\nprintf "%s" "$last"\n')
        fake.chmod(0o755)
        env = dict(os.environ, PATH=str(self.folder)+os.pathsep+os.environ["PATH"],
                   SHOHIN_REMOTE_DIR="/opt/my shohin", BOARD="board")
        name = "my clip's $(false).wav"
        args = [self.cli, "run", self.model, name, "--backend", "chip"]
        for opt in ([], ["--board", "board"], ["--board=board"]):
            result = subprocess.check_output([*args, *opt], env=env, text=True)
            remote = shlex.split(result)
            self.assertEqual(remote[:4], ["env", "-u", "BOARD", "/opt/my shohin/cli/shohin"])
            self.assertEqual(remote[4:], [str(arg) for arg in args[1:]])
        self.assertFalse(command(self.cli, "info", env=env)["board_probed"])
        command(*args, "--bo=board", env=env, ok=False)
        command(*args, "--board=-v", env=env, ok=False)
