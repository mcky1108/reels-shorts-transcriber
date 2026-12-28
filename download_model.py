"""Cohere 공식 저장소에서 받아쓰기 엔진(약 4.3GB)을 model_large 폴더로 받는다. 끊기면 다시 실행하면 이어 받는다."""
import os
from huggingface_hub import snapshot_download

snapshot_download('CohereLabs/cohere-transcribe-2.0', revision='e7a14c47621a0b2f905fe22e42f601ac0e218201',
                  local_dir=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model_large'),
                  allow_patterns=['*.json', '*.jinja', 'model.safetensors', 'alignment_tokenizer/*'], ignore_patterns=['tests/*', 'assets/*'])
print('OK')
