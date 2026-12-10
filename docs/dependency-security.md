# Применимость предупреждений зависимостей

Проверка 10 декабря 2026 года. OSV продолжает отмечать Hydra 1.3.2, Torch 2.9.1 и Transformers 4.57.1. Наличие записи в базе и достижимость опасного пути приложением проверяются отдельно.

## Проверенный путь

Приложение принимает аудио/видео, не принимает пользовательские веса, YAML-конфигурации или репозитории моделей. Веса safetensors/GGUF и локальный код закреплены ревизиями и хешами. Перед загрузкой выставляются HF_HUB_OFFLINE, TRANSFORMERS_OFFLINE, local_files_only.

На одном 30-секундном фрагменте отдельно проверены CPU и CUDA с подменой чувствительных API функциями, немедленно завершающими тест при вызове. Обе модели и распознавание 51 слова прошли. Вызовов torch.load, torch.jit.script, torch.lstm_cell, hydra.utils.instantiate, AutoModelForCausalLM.from_pretrained, GenerationMixin.load_custom_generate, Tokenizer.save_pretrained и Processor.save_pretrained не наблюдалось. В CUDA-прогоне также блокировался logging.config.dictConfig.

| Группа предупреждений | Фактический путь | Вывод в пределах проверки |
|---|---|---|
| Hydra instantiate / logging | GigaAM использует собственную функцию _instantiate с локальными классами. Hydra instantiate и конфигурирование логов не вызваны | Условие эксплуатации через недоверенный Hydra-конфиг в поддерживаемом сценарии отсутствует |
| Transformers config / custom generation / LightGlue | Локальный GigaAM AutoModel, фиксированная конфигурация без поля _attn_implementation_internal; LightGlue и custom generation не используются | Загрузка произвольной модели не является поддерживаемым входом приложения |
| Transformers Trainer / save_pretrained | Обучения и сохранения сторонних токенизаторов нет; потенциальные API не вызваны | Путь предупреждения не наблюдался |
| PyTorch pickle checkpoints | GigaAM и VAD используют safetensors, Nemotron GGUF; torch.load не вызван | Загрузка пользовательского pickle-checkpoint отсутствует |
| PyTorch lstm_cell / jit | RNNT использует nn.LSTM; torch.jit.script найден в функции экспорта ONNX, которой приложение не пользуется | Эти конкретные API не вызваны на CPU/CUDA в проверенных прогонах |

Это не доказательство отсутствия уязвимостей, не фаззинг и не автоматическое снятие всех предупреждений. Подмена локального кода/конфигурации нарушает предположение о доверенной установке. Декодеры аудио и нативные библиотеки имеют отдельную поверхность атаки. Обновление major-версий Torch/Transformers требует отдельной проверки GigaAM, поэтому вслепую не выполнялось.

## FFmpeg

В прежнем кандидате был FFmpeg 7.1.1. Официальная страница перечисляет последующие исправления безопасности ветки 7.1; пакет обновляется до 7.1.6 без перехода на новую major-версию.
Исходный архив проверен SHA-256 d1406dea139dba8b99409d78222272fe25fe30cc5dad7e11c70874f45e4ed17f и RSA-подписью с отпечатком FCF986EA15E6E293A5644F10B4322F04D67658D8.
Мы не воспроизводили эксплуатацию этих CVE на приложении и не утверждаем, что каждый из них затрагивал использованный набор кодеков.
[Официальный список исправлений](https://ffmpeg.org/security.html), [актуальная ветка 7.1](https://ffmpeg.org/download.html).

## Источники предупреждений

- [GHSA-29pf-2h5f-8g72](https://github.com/advisories/GHSA-29pf-2h5f-8g72) — HuggingFace transformers vulnerable to remote code execution
- [GHSA-2cp2-2r3c-7p7r](https://github.com/advisories/GHSA-2cp2-2r3c-7p7r) — Hydra: hydra.utils.instantiate with untrusted config can lead to code execution
- [GHSA-63cw-57p8-fm3p](https://github.com/advisories/GHSA-63cw-57p8-fm3p) — PyTorch Vulnerable to Remote Code Execution via Untrusted Checkpoint Files
- [GHSA-69w3-r845-3855](https://github.com/advisories/GHSA-69w3-r845-3855) — HuggingFace Transformers allows for arbitrary code execution in the `Trainer` class
- [GHSA-c3wx-c55w-pxjq](https://github.com/advisories/GHSA-c3wx-c55w-pxjq) — Hydra logging configuration permits unsafe callable resolution
- [GHSA-fgcw-684q-jj6r](https://github.com/advisories/GHSA-fgcw-684q-jj6r) — huggingface/transformers: Arbitrary Code Execution During Model Initialization in the LightGlue Model Loading Path
- [GHSA-qfhq-4f3w-5fph](https://github.com/advisories/GHSA-qfhq-4f3w-5fph) — PyTorch is vulnerable to memory corruption through its torch.lstm_cell function
- [GHSA-rrmf-rvhw-rf47](https://github.com/advisories/GHSA-rrmf-rvhw-rf47) — PyTorch is vulnerable to memory corruption through its torch.jit.script function
- [GHSA-x9r9-c232-4q39](https://github.com/advisories/GHSA-x9r9-c232-4q39) — Hugging Face Transformers downloads custom generation code before trust consent
- [GHSA-xrqw-3rrv-vx5w](https://github.com/advisories/GHSA-xrqw-3rrv-vx5w) — Transformers save_pretrained path traversal allows arbitrary file writes through chat template names
