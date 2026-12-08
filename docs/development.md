# Сборка Windows

Нужны Windows x64, uv, Inno Setup 6 (ISCC.exe в PATH или ISCC_PATH), .NET Framework C# compiler и MSYS2 с mingw-w64-x86_64-gcc, make и diffutils. GitHub Actions устанавливает эти зависимости автоматически.

Из корня репозитория выполните:

    uv run --python 3.12 --no-project python tools/build_windows.py

Сборщик получает переносимый Python, устанавливает CPU-версии PyTorch, скачивает модели с проверкой SHA-256 и собирает FFmpeg из исходников. Затем создаёт установщик и переносимый ZIP. GitHub Actions проверяет тихую установку и импорт зависимостей перед публикацией.

Результат находится в dist — установщик, полный ZIP и SHA256SUMS.txt. При выпуске новой версии нужно обновить VERSION в tools/build_windows.py, версию C#-запускателя и номер тега в workflow. Существующий опубликованный релиз автоматически не заменяется.
