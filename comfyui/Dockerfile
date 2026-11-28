# ComfyUI for DGX Spark (ARM64 + Blackwell GB10)
# NVIDIA 的 PyTorch 容器已經內建支援 GB10 的 PyTorch，不用自己裝
ARG BASE_IMAGE=nvcr.io/nvidia/pytorch:25.10-py3
FROM ${BASE_IMAGE}

ARG COMFYUI_REF=master
RUN git clone https://github.com/Comfy-Org/ComfyUI.git /opt/ComfyUI \
 && cd /opt/ComfyUI && git checkout "${COMFYUI_REF}"

WORKDIR /opt/ComfyUI

# 不重裝 torch，避免蓋掉 NVIDIA 為 GB10 編好的版本
RUN grep -viE '^(torch|torchvision|torchaudio)([<>=~ ]|$)' requirements.txt > /tmp/req.txt \
 && pip install --no-cache-dir -r /tmp/req.txt \
 && pip install --no-cache-dir "huggingface_hub[hf_xet]"

# 自訂節點（make-repo.sh 從原本的 DGX 複製過來）
COPY custom_nodes/ /opt/ComfyUI/custom_nodes/
RUN for f in /opt/ComfyUI/custom_nodes/*/requirements.txt; do \
      [ -f "$f" ] || continue; \
      grep -viE '^(torch|torchvision|torchaudio)([<>=~ ]|$)' "$f" > /tmp/cn.txt; \
      pip install --no-cache-dir -r /tmp/cn.txt || echo "WARN: $f install failed"; \
    done

COPY download_models.py models.txt /opt/

EXPOSE 8188
# 容器內開 0.0.0.0，但 compose 只把 8188 開給本機 127.0.0.1，外面連不到
CMD ["python", "main.py", "--listen", "0.0.0.0", "--port", "8188"]
