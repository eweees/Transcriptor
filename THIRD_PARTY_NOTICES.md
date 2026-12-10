# Сторонние компоненты

MIT в корне относится к собственному коду Транскрибатора. Она не заменяет лицензии зависимостей.

| Компонент | Назначение | Условия и источник |
|---|---|---|
| GigaAM-v4, веса и локальный код | Русская речь, VAD | MIT; [официальная модель](https://huggingface.co/ai-sage/GigaAM-v4), [текст](licenses/GigaAM-MIT.txt) |
| Nemotron-3-Diarization Q8_0 | Разделение говорящих | OpenMDW 1.1; [модель](https://huggingface.co/nvidia/Nemotron-3-Diarization), [текст](licenses/Nemotron-OpenMDW-1.1.txt) |
| NeMo-Speech.cpp 0.3.1 | Исполнение GGUF | Apache 2.0 и лицензии включённых библиотек; [уведомления](licenses/NeMoSpeech/nemo-speech/THIRD_PARTY_NOTICES.md) |
| 3D-Speaker / Sherpa-ONNX | Профили знакомых голосов | Apache 2.0; [3D-Speaker](licenses/3D-Speaker.txt), [Sherpa](licenses/Sherpa-ONNX.txt) |
| Python / Tcl-Tk | Runtime и интерфейс | Собственные лицензии Python и Tcl-Tk, копируются из фактической поставки |
| PyTorch / Torchaudio | Вычисления | BSD-подобные условия и уведомления поставки; [тексты](licenses/python-packages/) |
| Transformers | Загрузка локальной модели | Apache 2.0; [текст](licenses/python-packages/transformers-4.57.1.dist-info/licenses/LICENSE) |
| FFmpeg 7.1.6 | Декодирование записи | LGPL-сборка без GPL/nonfree-компонентов; исходный архив, COPYING и configure-flags в `licenses/ffmpeg-source` полного комплекта |
| Остальные Python-пакеты | Экспорт, аудио и служебные операции | Собственные лицензии, см. `licenses/python-packages` и `licenses/installed-packages.json` в поставке |

Иконки и лиса рисуются кодом проекта; внешние шрифты не распространяются. Интерфейс использует системный Segoe UI.
CUDA-комплект дополнительно содержит бинарные библиотеки NVIDIA с собственными уведомлениями в составе официальных колёс PyTorch и NeMo. Их реестр проверяется отдельно перед выпуском GPU-варианта.

Разрешение коммерческого использования моделей не заменяет соблюдения лицензий всего комплекта и прав на обрабатываемые записи.
OpenMDW требует сохранения текста лицензии и применимых уведомлений о происхождении. Проверка не является гарантией юридической совместимости любой сторонней модификации.

Старые `licenses/FFmpeg-GPL.txt` и `FFmpeg-build.txt` описывают прежнюю стороннюю сборку; они не описывают нынешний LGPL-бинарник.

Статически включаемые части MinGW/GCC сопровождаются текстами в licenses/ffmpeg-toolchain (GCC Runtime Library Exception, GPL и собственные условия MinGW). Эти условия относятся к соответствующим частям, не меняют MIT собственного кода.
Windows runtime также содержит Microsoft Distributable Code: применимые дополнительные условия приведены в licenses/python-runtime/LICENSE.txt полного комплекта. Их нельзя заменять MIT проекта.
