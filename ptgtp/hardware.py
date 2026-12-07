"""Dispositivos disponíveis no runtime instalado; sem fallback implícito."""
import os
import re


class DeviceError(ValueError):
    """Erro de configuração ou execução do dispositivo neural."""


def torch_runtime():
    try:
        import torch
        return torch
    except (ImportError, OSError) as exc:
        raise DeviceError("PyTorch indisponível. Instale o runtime compatível.") from exc


def available_devices():
    torch = torch_runtime()
    devices = [("cpu", "CPU")]
    for backend, title in (("cuda", "ROCm" if getattr(torch.version, "hip", None) else "CUDA"),
                           ("xpu", "Intel XPU")):
        try:
            api = getattr(torch, backend)
            if api.is_available():
                for index in range(api.device_count()):
                    devices.append((f"{backend}:{index}", f"{title} · {api.get_device_name(index)}"))
        except (AttributeError, RuntimeError, OSError):
            continue
    try:
        if torch.backends.mps.is_available() and os.environ.get("PYTORCH_ENABLE_MPS_FALLBACK") != "1":
            devices.append(("mps", "Apple Metal (MPS)"))
    except (AttributeError, RuntimeError, OSError):
        pass
    return devices


def resolve_device(device):
    if not isinstance(device, str) or not re.fullmatch(r"cpu|mps|(?:cuda|xpu):\d+", device):
        raise DeviceError("Dispositivo inválido. Escolha CPU ou um dispositivo detectado.")
    if device not in dict(available_devices()):
        raise DeviceError("Dispositivo neural selecionado indisponível no PyTorch instalado.")
    return torch_runtime().device(device)
