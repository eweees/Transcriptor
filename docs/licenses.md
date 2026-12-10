# Лицензии и состав поставки

| Компонент | Лицензия | Оригинальный текст |
| --- | --- | --- |
| GigaAM-v4 | MIT | [GigaAM](../licenses/GigaAM-MIT.txt) |
| Nemotron-3-Diarization | OpenMDW 1.1 | [Nemotron](../licenses/Nemotron-OpenMDW-1.1.txt) |
| NeMo-Speech.cpp и встроенные библиотеки | Apache 2.0, MIT и другие | [NeMo-Speech](../licenses/NeMoSpeech/) |
| 3D-Speaker | Apache 2.0 | [3D-Speaker](../licenses/3D-Speaker.txt) |
| Sherpa-ONNX | Apache 2.0 | [Sherpa-ONNX](../licenses/Sherpa-ONNX.txt) |
| Python-зависимости | Лицензии соответствующих пакетов | [Тексты](../licenses/python-packages/) |

В полный ZIP дополнительно копируются лицензионные тексты фактически установленных Python-пакетов, лицензии Python runtime и список их версий в licenses/installed-packages.json.

FFmpeg для текущей Windows-поставки собирается отдельно без включения флагов --enable-gpl и --enable-nonfree. Соответствующий исходный архив FFmpeg 7.1.6, тексты COPYING и параметры конфигурации входят в ZIP в licenses/ffmpeg-source. Файлы FFmpeg-GPL.txt и FFmpeg-build.txt в исходном репозитории относятся к ранее использованной Windows-сборке FFmpeg.

Собственный код приложения распространяется по [MIT](../LICENSE). Эта лицензия не заменяет лицензии моделей и библиотек. Полный обзор: [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). Дополнительные тексты лицензий пакетов без вложенного LICENSE сохранены с источниками и SHA-256 в licenses/additional-license-sources.json.

Оригинальные проекты — [GigaAM-v4](https://huggingface.co/ai-sage/GigaAM-v4), [Nemotron](https://huggingface.co/nvidia/Nemotron-3-Diarization), [NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp), [FFmpeg](https://ffmpeg.org/).
