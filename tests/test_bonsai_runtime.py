"""Runtime contracts for switching between local Bonsai 27B generations."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import launch_pi
from piharness import api, config, memory, models


OLD = Path("Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf")
NEW = Path("Ternary-Bonsai-2.5-27B-Uncensored-PTQ1_0.gguf")


class BonsaiRuntimeTests(unittest.TestCase):
    def test_distinct_aliases_and_projectors(self):
        for model, version, own, other in (
            (OLD, "2", "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf", "mmproj-Ternary-Bonsai-2.5-27B-F16.gguf"),
            (NEW, "2.5", "mmproj-Ternary-Bonsai-2.5-27B-F16.gguf", "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf"),
        ):
            with self.subTest(version=version):
                self.assertEqual(api.model_id(model), f"bonsai-{version}-27b")
                self.assertEqual(api.is_bonsai_2_27b(model), version == "2")
                self.assertEqual(api.is_bonsai_25_27b(model), version == "2.5")
                self.assertTrue(models.projector_matches(model, Path(own)))
                self.assertFalse(models.projector_matches(model, Path(other)))

    def test_discovery_does_not_pair_old_projector_with_new_weights(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "MODELS", Path(tmp)):
            projector = config.MODELS / "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf"
            ambiguous = config.MODELS / "Ternary-Bonsai-2-mmproj-Q8_0.gguf"
            for file in (config.MODELS / OLD, config.MODELS / NEW, projector, ambiguous):
                file.write_bytes(b"GGUF")
            self.assertEqual(models.matching_projectors(config.MODELS / OLD), [projector.resolve()])
            self.assertEqual(models.matching_projectors(config.MODELS / NEW), [])

    def test_pi_and_prism_keep_sampling_when_switching_in_one_workspace(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "pi_data_dir", return_value=Path(tmp)), \
                patch.object(launch_pi, "git_bash", return_value="bash"):
            for model in (NEW, OLD, NEW):
                with self.subTest(model=model):
                    data = launch_pi.configure(model, None, 65536)
                    settings = json.loads((data / "settings.json").read_text(encoding="utf8"))
                    providers = json.loads((data / "models.json").read_text(encoding="utf8"))["providers"]
                    selected, = providers["piharness"]["models"]
                    self.assertEqual(settings["defaultModel"], api.model_id(model))
                    self.assertEqual(selected["id"], api.model_id(model))
                    self.assertEqual(selected["name"], model.name)
                    self.assertEqual(selected["input"], ["text"])
                    self.assertEqual(selected["contextWindow"], 65536)
                    self.assertEqual(selected["maxTokens"], 16384)
                    self.assertEqual(selected["samplingParams"], {
                        "temperature": 0.7, "top_p": 0.8, "top_k": 20,
                        "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0,
                    })
                    self.assertEqual(memory.llama_model_args(model), memory.llama_model_args(OLD))
                    self.assertIn("--presence-penalty", memory.llama_model_args(model))

    def test_other_sizes_keep_generic_parameters(self):
        model = Path("Ternary-Bonsai-2.5-9B-PTQ1_0.gguf")
        self.assertFalse(models.is_bonsai_25_27b(model))
        self.assertEqual(memory.llama_model_args(model), ["--reasoning", "off"])
