"""Open-weight model identity policy. Availability comes from live catalogs."""
import re

GEMMA = {"gemma-4-31b-it", "gemma-4-26b-a4b-it"}
QWEN = {"qwen/qwen3.8-27b", "qwen/qwen3-32b", "qwen/qwen3-coder-480b-a35b-instruct",
        "qwen/qwen3-coder-next", "qwen/qwen3-next-80b-a3b-instruct"}
NEMOTRON = {"nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3-super-120b-a12b",
            "nvidia/nemotron-3.5-lightning", "nvidia/nemotron-3.5-super-vl-120b-a12b"}
OSS = {"openai/gpt-oss-120b", "openai/gpt-oss-20b"}
NVIDIA = OSS | QWEN | NEMOTRON | {"moonshotai/kimi-k2.5"}
GROQ = OSS | QWEN
OPEN = NVIDIA | {"google/"+m for m in GEMMA} | {"qwen/qwen3-coder","z-ai/glm-5.3"}

# Permit catalog aliases only with a recognized upstream weight identity and vendor.
WEIGHTS = {m.casefold():m.split("/")[0] for m in OPEN if m!="qwen/qwen3-coder"}
WEIGHTS.update({"zai-org/glm-5.3":"z-ai",
                "nvidia/nvidia-nemotron-3-ultra-550b-a55b-nvfp4":"nvidia",
                "nvidia/nvidia-nemotron-3-super-120b-a12b-bf16":"nvidia"})


def compatible(row):
    if row.get("active", True) is not True:
        return False
    arch=row.get("architecture") or {}
    if not isinstance(arch,dict):
        return False
    for key in ("input_modalities","output_modalities"):
        modes=row.get(key,arch.get(key,["text"]))
        if not isinstance(modes,list) or "text" not in modes:
            return False
    size=row.get("context_length",row.get("context_window"))
    if size is not None and (type(size) is not int or size<8192):
        return False
    return True


def openrouter(name,row):
    if not name.endswith(":free"):
        return False
    base=name[:-5]
    if base in OPEN:
        return True
    upstream=row.get("hugging_face_id")
    return (isinstance(upstream,str) and bool(re.fullmatch(r"[a-z0-9-]+/[a-z0-9._-]+",base))
            and WEIGHTS.get(upstream.casefold())==base.split("/")[0])


