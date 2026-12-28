"""큰 받아쓰기 모델을 메모리를 적게 써서 연다: 앞부분(인코더) 가중치는 int8로 들고 있다가 계산할 때만 float32로 푼다.
계산까지 int8로 하면(동적 양자화) 이 모델은 정확도가 크게 떨어졌다(2026-12-28 시험). 그렇게 바꾸지 말 것."""
import os, re
import torch


class Lite(torch.nn.Module):
    def __init__(self, w, b, conv):
        super().__init__()
        self.conv, self.b = conv, b          # conv: 폭 1짜리 합성곱을 선형 층으로 계산
        self.k = w.abs().amax(1, keepdim=True).clamp(min=1e-9) / 127
        self.w = (w / self.k).round().to(torch.int8)

    def forward(self, x):
        x = x.transpose(1, 2) if self.conv else x
        y = torch.nn.functional.linear(x, self.w.float().mul_(self.k), self.b)
        return y.transpose(1, 2) if self.conv else y


def load(path):
    from accelerate import init_empty_weights
    from safetensors import safe_open
    from transformers import AutoConfig, AutoModelForSpeechSeq2Seq, GenerationConfig
    from transformers.conversion_mapping import get_checkpoint_conversion_mapping
    config = AutoConfig.from_pretrained(path)
    with init_empty_weights(include_buffers=False):
        model = AutoModelForSpeechSeq2Seq.from_config(config, dtype=torch.float32)
    own = lambda t: torch.nn.Parameter(t, requires_grad=False)
    with safe_open(os.path.join(path, 'model.safetensors'), 'pt') as f:
        have, keys, used = set(model.state_dict()), {}, set()
        rules = [(r.source_patterns[0], r.target_patterns[0]) for r in get_checkpoint_conversion_mapping(config.model_type)]
        for k in f.keys():
            n = k
            for a, b in rules:
                n = re.sub(a, b, n)
            if not k.startswith('preprocessor.'):
                keys[n if n in have else 'model.' + n] = k

        def get(n):
            if n not in keys:
                return None
            used.add(n)
            t = f.get_tensor(keys[n])
            return t.float() if t.is_floating_point() else t.clone()
        for name, mod in list(model.named_modules()):
            conv = type(mod) is torch.nn.Conv1d and mod.kernel_size == (1,) and mod.groups == 1 and mod.stride == (1,)
            if name.startswith('model.encoder.') and (conv or type(mod) is torch.nn.Linear):
                w, b = get(name + '.weight'), get(name + '.bias')
                assert w is not None and (b is None) == (mod.bias is None), name
                parent, _, leaf = name.rpartition('.')
                setattr(model.get_submodule(parent), leaf, Lite(w.squeeze(2) if conv else w, b, conv))
                continue
            for k, p in list(mod.named_parameters(recurse=False)):
                t = get(f'{name}.{k}' if name else k)
                if t is None and name == 'proj_out':
                    t = get('model.decoder.embed_tokens.weight')
                assert t is not None and t.shape == p.shape, (name, k)
                mod._parameters[k] = own(t)
            for k, _ in list(mod.named_buffers(recurse=False)):
                t = get(f'{name}.{k}' if name else k)
                if t is not None:
                    mod._buffers[k] = t
        assert used == set(keys), sorted(set(keys) - used)[:5]
    model.generation_config = GenerationConfig.from_pretrained(path)
    return model.eval()
