import os
import sys
import types
import unittest
from unittest.mock import patch

from model_service import main


class ModelServiceConfigurationTests(unittest.TestCase):
    def tearDown(self) -> None:
        main.model_device.cache_clear()
        main.embedding_model.cache_clear()
        main.reranker_model.cache_clear()

    def test_boolean_and_positive_integer_environment_parsing(self) -> None:
        with patch.dict(
            os.environ,
            {"MODEL_USE_FP16": "yes", "MODEL_EMBED_BATCH_SIZE": "16"},
        ):
            self.assertTrue(main.env_bool("MODEL_USE_FP16", False))
            self.assertEqual(main.positive_int("MODEL_EMBED_BATCH_SIZE", 8), 16)

        with patch.dict(os.environ, {"MODEL_EMBED_BATCH_SIZE": "0"}):
            with self.assertRaisesRegex(RuntimeError, "must be positive"):
                main.positive_int("MODEL_EMBED_BATCH_SIZE", 8)

    def test_auto_device_uses_cuda_when_available(self) -> None:
        fake_torch = types.SimpleNamespace(
            cuda=types.SimpleNamespace(is_available=lambda: True)
        )
        with (
            patch.dict(os.environ, {"MODEL_DEVICE": "auto"}),
            patch.dict(sys.modules, {"torch": fake_torch}),
        ):
            main.model_device.cache_clear()
            self.assertEqual(main.model_device(), "cuda:0")
            self.assertTrue(main.use_fp16())

    def test_invalid_device_is_rejected(self) -> None:
        with patch.dict(os.environ, {"MODEL_DEVICE": "tpu"}):
            main.model_device.cache_clear()
            with self.assertRaisesRegex(RuntimeError, "Unsupported MODEL_DEVICE"):
                main.model_device()

    def test_hashing_health_does_not_load_large_models(self) -> None:
        with patch.dict(os.environ, {"MODEL_BACKEND": "hashing"}):
            self.assertEqual(
                main.health(),
                {
                    "status": "ok",
                    "backend": "hashing",
                    "device": "cpu",
                    "fp16": False,
                    "embedding_loaded": False,
                    "reranker_loaded": False,
                },
            )


if __name__ == "__main__":
    unittest.main()
