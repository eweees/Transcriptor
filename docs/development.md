# Сборка Windows

Нужны Windows x64, uv, .NET Framework C# compiler и MSYS2 с mingw-w64-x86_64-gcc, make и diffutils. GitHub Actions устанавливает эти зависимости автоматически.

Из корня репозитория выполните:

    uv run --python 3.12 --no-project python tools/build_windows.py

Сборщик получает переносимый Python, устанавливает CPU-версии PyTorch, скачивает модели с проверкой SHA-256 и собирает FFmpeg из исходников. Затем проверяет запуск из пути с кириллицей, распознавание, диаризацию, экспорт и очередь.

Результат находится в dist — полный ZIP, ZIP обновления и SHA256SUMS.txt. При выпуске новой версии нужно обновить VERSION в tools/build_windows.py, версию C#-запускателей и номер тега в workflow. Существующий опубликованный релиз автоматически не заменяется.
