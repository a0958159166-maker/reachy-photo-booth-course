"""下載工作流程用到的模型檔。

用法（setup.sh 會自動執行）：
  python /opt/download_models.py /wf/<工作流程>.json

只下載工作流程裡有提到、而且 models.txt 有登記的檔案；已經存在的會跳過。
"""
import json
import os
import shutil
import sys
from pathlib import Path

from huggingface_hub import hf_hub_download

MODELS = Path("/opt/ComfyUI/models")
CATALOG = Path("/opt/models.txt")
EXTS = (".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".bin")


def referenced_files(workflow_path: str) -> set[str]:
    found: set[str] = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and x.lower().endswith(EXTS):
            found.add(os.path.basename(x))

    walk(json.loads(Path(workflow_path).read_text(encoding="utf-8")))
    return found


def catalog() -> dict[str, tuple[str, str, str]]:
    out = {}
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sub, repo, path = line.split()
        out[os.path.basename(path)] = (sub, repo, path)
    return out


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    needed = referenced_files(sys.argv[1])
    cat = catalog()
    staging = MODELS / ".download"
    missing = []
    for name in sorted(needed):
        if name not in cat:
            # 已經在 models 底下任何子資料夾就不用管
            if any(MODELS.rglob(name)):
                print(f"  ✅ {name}（已存在）")
            else:
                missing.append(name)
            continue
        sub, repo, path = cat[name]
        target = MODELS / sub / name
        if target.exists():
            print(f"  ✅ {name}（已存在，跳過）")
            continue
        print(f"  ⬇️  {name} ← {repo}")
        target.parent.mkdir(parents=True, exist_ok=True)
        got = hf_hub_download(repo_id=repo, filename=path, local_dir=staging)
        shutil.move(got, target)
        print(f"  ✅ {name}")
    shutil.rmtree(staging, ignore_errors=True)
    if missing:
        print("\n⚠️  下面這些檔案工作流程有用到，但不知道去哪下載：")
        for m in missing:
            print(f"     - {m}")
        print("   請從原本的 DGX 複製到 models/comfyui/<對應的子資料夾>/，")
        print("   或把下載位置加進 comfyui/models.txt 再重跑。")
        return 1
    print("\n模型都準備好了。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
