import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ptgtp.hardware import available_devices, resolve_device, DeviceError
from ptgtp.neural import predict_many, torch_model
from ptgtp.core import prepare


class HardwareTests(unittest.TestCase):
    def test_cpu_present(self):
        self.assertEqual(dict(available_devices())["cpu"], "CPU")
        self.assertEqual(resolve_device("cpu").type, "cpu")

    def test_unavailable_and_invalid_device(self):
        with patch("ptgtp.hardware.available_devices", return_value=[("cpu", "CPU")]):
            with self.assertRaises(DeviceError):
                resolve_device("cuda:0")
            with self.assertRaises(DeviceError):
                resolve_device("auto")

    def test_selected_device_is_used(self):
        for device, _ in available_devices():
            model = torch_model(device)
            expected = resolve_device(device)
            self.assertEqual(next(model.parameters()).device.type, expected.type)
            if expected.index is not None:
                self.assertEqual(next(model.parameters()).device.index, expected.index)
            rows = list(predict_many(["Um texto de exemplo.", "Outro texto para revisar."], batch_size=2, device=device))
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertAlmostEqual(sum(row.values()), 1.0, places=5)

    def test_invalid_device_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, out = root / "a.txt", root / "out.jsonl"
            source.write_text("Um texto.", encoding="utf-8")
            with self.assertRaises(DeviceError):
                prepare(source, out, advanced=True, device="invalid")
            self.assertFalse(out.exists())

    def test_non_neural_processing_does_not_need_gpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, out = root / "a.txt", root / "out.jsonl"
            source.write_text("Um texto.", encoding="utf-8")
            report = prepare(source, out, advanced=False, device="invalid")
            self.assertIsNone(report["neural_device"])
            self.assertEqual(report["accepted"], 1)
